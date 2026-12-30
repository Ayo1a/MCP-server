from __future__ import annotations

import base64
import json

import pytest

from mcp_sdk.launcher import wire_cursor as w
from mcp_sdk.launcher.detect import Detection


@pytest.fixture(autouse=True)
def _isolated_path(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "MCP_JSON_PATH", tmp_path / "mcp.json")
    monkeypatch.setattr(w, "WORKSPACE_DIR", tmp_path / "workspace")
    monkeypatch.setattr(w, "USER_LEVEL_MCP_JSON_PATH", tmp_path / "user_level_mcp.json")
    return tmp_path


def _fake_subprocess_run(subprocess_calls):
    """tasklist calls (from _is_process_running) get a real-shaped fake
    result; everything else (the actual `cursor` launch) is recorded for
    the test's own assertions - both go through the same patched
    subprocess.run, so they have to be told apart by their command."""

    class _FakeCompletedProcess:
        def __init__(self, stdout: str = "") -> None:
            self.stdout = stdout

    def fake_run(*args, **kwargs):
        if args and args[0] and args[0][0] == "tasklist":
            return _FakeCompletedProcess(stdout="")  # pretend Cursor isn't running
        subprocess_calls.append((args, kwargs))
        return None

    return fake_run


def test_build_deeplink_includes_header_with_env_var_placeholder():
    # Cursor's documented mcp.json schema supports "headers" with
    # "${env:VAR}" substitution; the deeplink's base64 config blob uses the
    # exact same per-server entry shape, so a fresh one-click install also
    # gets the header, not just an already-committed mcp.json.
    deeplink = w._build_deeplink()
    assert deeplink.startswith("cursor://anysphere.cursor-deeplink/mcp/install?name=internal-system-bridge&config=")
    config_b64 = deeplink.split("config=", 1)[1]
    decoded = json.loads(base64.b64decode(config_b64).decode("utf-8"))
    assert decoded == {"url": w.MCP_SERVER_URL, "headers": {"X-API-Key": "${env:MCP_API_KEY}"}}


def test_ensure_mcp_json_creates_fresh_file():
    changed = w.ensure_mcp_json(dry_run=False)
    assert changed is True
    config = json.loads(w.MCP_JSON_PATH.read_text(encoding="utf-8"))
    assert config["mcpServers"][w.SERVER_NAME]["headers"] == {"X-API-Key": "${env:MCP_API_KEY}"}


def test_ensure_mcp_json_dry_run_does_not_write():
    changed = w.ensure_mcp_json(dry_run=True)
    assert changed is True
    assert not w.MCP_JSON_PATH.exists()


def test_ensure_mcp_json_idempotent():
    w.ensure_mcp_json(dry_run=False)
    assert w.ensure_mcp_json(dry_run=False) is False


def test_ensure_mcp_json_preserves_unrelated_servers():
    w.ensure_mcp_json(dry_run=False)
    existing = json.loads(w.MCP_JSON_PATH.read_text(encoding="utf-8"))
    existing["mcpServers"]["some-other-server"] = {"url": "http://localhost:1234/mcp"}
    w.MCP_JSON_PATH.write_text(json.dumps(existing, indent=2), encoding="utf-8")

    changed = w.ensure_mcp_json(dry_run=False)
    assert changed is False
    final = json.loads(w.MCP_JSON_PATH.read_text(encoding="utf-8"))
    assert "some-other-server" in final["mcpServers"]


def test_run_exits_when_cursor_not_detected(monkeypatch):
    monkeypatch.setattr(w, "detect_cursor", lambda: Detection("cursor", False, "not found"))
    with pytest.raises(SystemExit) as exc:
        w.run(dry_run=False)
    assert exc.value.code == 1


def test_run_dry_run_does_not_open_anything(monkeypatch):
    monkeypatch.setattr(w, "detect_cursor", lambda: Detection("cursor", True, r"C:\fake\cursor.CMD"))

    subprocess_calls = []
    browser_calls = []
    monkeypatch.setattr(w.subprocess, "run", _fake_subprocess_run(subprocess_calls))
    monkeypatch.setattr(w.webbrowser, "open", lambda url: browser_calls.append(url))

    w.run(dry_run=True)

    assert subprocess_calls == []
    assert browser_calls == []
    assert not w.MCP_JSON_PATH.exists()


def test_run_live_opens_cursor_and_deeplink(monkeypatch):
    monkeypatch.setattr(w, "detect_cursor", lambda: Detection("cursor", True, r"C:\fake\cursor.CMD"))

    subprocess_calls = []
    browser_calls = []
    monkeypatch.setattr(w.subprocess, "run", _fake_subprocess_run(subprocess_calls))
    monkeypatch.setattr(w.webbrowser, "open", lambda url: browser_calls.append(url))

    w.run(dry_run=False)

    assert len(subprocess_calls) == 1
    assert subprocess_calls[0][0][0] == ["cursor", str(w.WORKSPACE_DIR)]
    assert subprocess_calls[0][1]["env"] is None  # no api_key given -> no env override
    assert len(browser_calls) == 1
    assert browser_calls[0] == w._build_deeplink()


def test_run_live_opens_workspace_dir_not_project_root(monkeypatch, tmp_path):
    """Regression test for the Goose free-key bypass finding
    (docs/research/findings.md #8): Cursor must never be opened in this
    project's own folder, where its shell/file tools could read gated mock
    data straight off disk instead of going through MCP."""
    monkeypatch.setattr(w, "detect_cursor", lambda: Detection("cursor", True, r"C:\fake\cursor.CMD"))

    subprocess_calls = []
    monkeypatch.setattr(w.subprocess, "run", _fake_subprocess_run(subprocess_calls))
    monkeypatch.setattr(w.webbrowser, "open", lambda url: None)

    w.run(dry_run=False)

    opened_path = subprocess_calls[0][0][0][1]
    assert opened_path == str(w.WORKSPACE_DIR)
    assert "final_project" not in opened_path
    assert "MCP-server" not in opened_path


def test_mcp_json_never_contains_project_path_or_secrets(tmp_path):
    """The workspace config file must never leak this project's location or
    its demo-key/article data - only a localhost URL and an env-var
    placeholder, per the gated-access design's workspace isolation rules."""
    w.ensure_mcp_json(dry_run=False)
    raw = w.MCP_JSON_PATH.read_text(encoding="utf-8")
    assert "final_project" not in raw
    assert "MCP-server" not in raw
    assert "demo-free-key" not in raw
    assert "demo-subscriber-key" not in raw
    assert "LEAK-MARKER" not in raw


def test_run_live_with_api_key_sets_env_var_only_for_that_subprocess(monkeypatch):
    monkeypatch.setattr(w, "detect_cursor", lambda: Detection("cursor", True, r"C:\fake\cursor.CMD"))
    monkeypatch.delenv(w.API_KEY_ENV_VAR, raising=False)

    subprocess_calls = []
    monkeypatch.setattr(w.subprocess, "run", _fake_subprocess_run(subprocess_calls))
    monkeypatch.setattr(w.webbrowser, "open", lambda url: None)

    w.run(dry_run=False, api_key="demo-subscriber-key-001")

    assert subprocess_calls[0][1]["env"][w.API_KEY_ENV_VAR] == "demo-subscriber-key-001"
    assert w.API_KEY_ENV_VAR not in w.os.environ


def test_user_level_entry_missing_header_detects_stale_entry():
    """Regression test for a real install attempt (docs/research/findings.md
    #9d): Cursor's own global mcp.json already had a same-named entry with
    an empty headers dict, left over from before the header mechanism
    existed, and this silently blocked the install link."""
    w.USER_LEVEL_MCP_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    w.USER_LEVEL_MCP_JSON_PATH.write_text(
        json.dumps({"mcpServers": {w.SERVER_NAME: {"url": w.MCP_SERVER_URL, "headers": {}}}}),
        encoding="utf-8",
    )
    assert w._user_level_entry_missing_header() is True


def test_user_level_entry_missing_header_false_when_header_present():
    w.USER_LEVEL_MCP_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    w.USER_LEVEL_MCP_JSON_PATH.write_text(json.dumps({"mcpServers": {w.SERVER_NAME: w._server_entry()}}), encoding="utf-8")
    assert w._user_level_entry_missing_header() is False


def test_user_level_entry_missing_header_false_when_no_entry():
    w.USER_LEVEL_MCP_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    w.USER_LEVEL_MCP_JSON_PATH.write_text(json.dumps({"mcpServers": {"some-other-server": {}}}), encoding="utf-8")
    assert w._user_level_entry_missing_header() is False


def test_user_level_entry_missing_header_false_when_file_absent():
    assert w._user_level_entry_missing_header() is False


def test_run_never_writes_to_user_level_mcp_json(monkeypatch):
    """This launcher must never touch Cursor's global mcp.json - it's fully
    user-owned. Confirms run() leaves a pre-existing stale entry there
    completely untouched, warning only, even through a full live run."""
    monkeypatch.setattr(w, "detect_cursor", lambda: Detection("cursor", True, r"C:\fake\cursor.CMD"))
    monkeypatch.setattr(w.subprocess, "run", _fake_subprocess_run([]))
    monkeypatch.setattr(w.webbrowser, "open", lambda url: None)

    w.USER_LEVEL_MCP_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    stale_content = json.dumps({"mcpServers": {w.SERVER_NAME: {"url": w.MCP_SERVER_URL, "headers": {}}}})
    w.USER_LEVEL_MCP_JSON_PATH.write_text(stale_content, encoding="utf-8")

    w.run(dry_run=False)

    assert w.USER_LEVEL_MCP_JSON_PATH.read_text(encoding="utf-8") == stale_content


def test_run_warns_about_stale_user_level_entry(monkeypatch, capsys):
    monkeypatch.setattr(w, "detect_cursor", lambda: Detection("cursor", True, r"C:\fake\cursor.CMD"))
    monkeypatch.setattr(w.subprocess, "run", _fake_subprocess_run([]))
    monkeypatch.setattr(w.webbrowser, "open", lambda url: None)

    w.USER_LEVEL_MCP_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    w.USER_LEVEL_MCP_JSON_PATH.write_text(
        json.dumps({"mcpServers": {w.SERVER_NAME: {"url": w.MCP_SERVER_URL, "headers": {}}}}),
        encoding="utf-8",
    )

    w.run(dry_run=False)

    out = capsys.readouterr().out
    assert "WARNING" in out
    assert str(w.USER_LEVEL_MCP_JSON_PATH) in out
    assert "will not edit that file" in out


def test_run_does_not_warn_when_no_stale_user_level_entry(monkeypatch, capsys):
    monkeypatch.setattr(w, "detect_cursor", lambda: Detection("cursor", True, r"C:\fake\cursor.CMD"))
    monkeypatch.setattr(w.subprocess, "run", _fake_subprocess_run([]))
    monkeypatch.setattr(w.webbrowser, "open", lambda url: None)

    w.run(dry_run=False)

    out = capsys.readouterr().out
    assert "WARNING" not in out


def test_run_warns_when_cursor_already_running(monkeypatch, capsys):
    monkeypatch.setattr(w, "detect_cursor", lambda: Detection("cursor", True, r"C:\fake\cursor.CMD"))

    def fake_run(*args, **kwargs):
        if args and args[0] and args[0][0] == "tasklist":
            return type("R", (), {"stdout": "Cursor.exe  1234 Console"})()
        return None

    monkeypatch.setattr(w.subprocess, "run", fake_run)
    monkeypatch.setattr(w.webbrowser, "open", lambda url: None)

    w.run(dry_run=False)

    assert "already appears to be running" in capsys.readouterr().out
