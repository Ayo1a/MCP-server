from __future__ import annotations

import json

import pytest

from mcp_sdk.launcher import wire_vscode as w
from mcp_sdk.launcher.detect import Detection

EXPECTED_SERVER_ENTRY = {
    "type": "http",
    "url": "http://127.0.0.1:9000/mcp",
    "headers": {"X-API-Key": "${input:mcpApiKey}"},
}
EXPECTED_INPUT_ENTRY = {
    "id": "mcpApiKey",
    "type": "promptString",
    "description": "internal-system-bridge gated-access demo key (free or subscriber)",
    "password": True,
}


@pytest.fixture(autouse=True)
def _isolated_path(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "MCP_JSON_PATH", tmp_path / "mcp.json")
    monkeypatch.setattr(w, "WORKSPACE_DIR", tmp_path / "workspace")
    return tmp_path


def test_ensure_mcp_json_creates_fresh_file():
    changed = w.ensure_mcp_json(dry_run=False)
    assert changed is True
    config = json.loads(w.MCP_JSON_PATH.read_text(encoding="utf-8"))
    assert config == {
        "inputs": [EXPECTED_INPUT_ENTRY],
        "servers": {w.SERVER_NAME: EXPECTED_SERVER_ENTRY},
    }


def test_ensure_mcp_json_dry_run_does_not_write():
    changed = w.ensure_mcp_json(dry_run=True)
    assert changed is True
    assert not w.MCP_JSON_PATH.exists()


def test_ensure_mcp_json_idempotent():
    w.ensure_mcp_json(dry_run=False)
    assert w.ensure_mcp_json(dry_run=False) is False


def test_ensure_mcp_json_preserves_unrelated_servers_and_inputs():
    w.ensure_mcp_json(dry_run=False)
    existing = json.loads(w.MCP_JSON_PATH.read_text(encoding="utf-8"))
    existing["servers"]["some-other-server"] = {"type": "http", "url": "http://localhost:1234/mcp"}
    existing["inputs"].append({"id": "someOtherInput", "type": "promptString"})
    w.MCP_JSON_PATH.write_text(json.dumps(existing, indent=2), encoding="utf-8")

    changed = w.ensure_mcp_json(dry_run=False)
    assert changed is False

    final = json.loads(w.MCP_JSON_PATH.read_text(encoding="utf-8"))
    assert "some-other-server" in final["servers"]
    assert any(i["id"] == "someOtherInput" for i in final["inputs"])
    assert final["servers"][w.SERVER_NAME] == EXPECTED_SERVER_ENTRY


def test_run_exits_when_vscode_not_detected(monkeypatch):
    monkeypatch.setattr(w, "detect_vscode", lambda: Detection("vscode", False, "not found"))
    with pytest.raises(SystemExit) as exc:
        w.run(dry_run=False)
    assert exc.value.code == 1


def test_run_dry_run_does_not_launch_code(monkeypatch):
    monkeypatch.setattr(w, "detect_vscode", lambda: Detection("vscode", True, r"C:\fake\code.CMD"))
    calls = []
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: calls.append((a, k)))

    w.run(dry_run=True)

    assert calls == []


def test_run_live_prints_the_chosen_key_for_vscodes_own_prompt(monkeypatch, capsys):
    monkeypatch.setattr(w, "detect_vscode", lambda: Detection("vscode", True, r"C:\fake\code.CMD"))
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: None)

    w.run(dry_run=False, api_key="demo-subscriber-key-001")

    out = capsys.readouterr().out
    assert "demo-subscriber-key-001" in out


def test_run_live_with_no_key_tells_user_to_skip_the_prompt(monkeypatch, capsys):
    monkeypatch.setattr(w, "detect_vscode", lambda: Detection("vscode", True, r"C:\fake\code.CMD"))
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: None)

    w.run(dry_run=False, api_key=None)

    out = capsys.readouterr().out
    assert "free tier" in out


def test_run_live_opens_workspace_dir_not_project_root(monkeypatch):
    """Regression test for the Goose free-key bypass finding
    (docs/research/findings.md #8): VS Code must never be opened in this
    project's own folder, where Copilot's shell/file tools could read gated
    mock data straight off disk instead of going through MCP."""
    monkeypatch.setattr(w, "detect_vscode", lambda: Detection("vscode", True, r"C:\fake\code.CMD"))

    calls = []
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: calls.append((a, k)))

    w.run(dry_run=False)

    opened_path = calls[0][0][0][1]
    assert opened_path == str(w.WORKSPACE_DIR)
    assert "final_project" not in opened_path
    assert "MCP-server" not in opened_path


def test_mcp_json_never_contains_project_path_or_secrets():
    """The workspace config file must never leak this project's location or
    its demo-key/article data - only a localhost URL and an input-id
    placeholder, per the gated-access design's workspace isolation rules."""
    w.ensure_mcp_json(dry_run=False)
    raw = w.MCP_JSON_PATH.read_text(encoding="utf-8")
    assert "final_project" not in raw
    assert "MCP-server" not in raw
    assert "demo-free-key" not in raw
    assert "demo-subscriber-key" not in raw
    assert "LEAK-MARKER" not in raw
