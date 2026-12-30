from __future__ import annotations

import json

import pytest

from mcp_sdk.launcher import wire_gemini_cli as w
from mcp_sdk.launcher.detect import Detection


@pytest.fixture(autouse=True)
def _isolated_path(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "TRUSTED_FOLDERS_PATH", tmp_path / "trustedFolders.json")
    monkeypatch.setattr(w, "SETTINGS_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(w, "WORKSPACE_DIR", tmp_path / "workspace")
    return tmp_path


def test_ensure_trusted_creates_fresh_file():
    changed = w.ensure_trusted(dry_run=False)
    assert changed is True
    trusted = json.loads(w.TRUSTED_FOLDERS_PATH.read_text(encoding="utf-8"))
    assert trusted[w._normalized_workspace_path()] == "TRUST_FOLDER"


def test_ensure_trusted_dry_run_does_not_write():
    changed = w.ensure_trusted(dry_run=True)
    assert changed is True
    assert not w.TRUSTED_FOLDERS_PATH.exists()


def test_ensure_trusted_idempotent():
    w.ensure_trusted(dry_run=False)
    assert w.ensure_trusted(dry_run=False) is False


def test_ensure_trusted_preserves_other_trusted_folders():
    w.TRUSTED_FOLDERS_PATH.write_text(
        json.dumps({"c:/some/other/stale/path": "TRUST_FOLDER"}, indent=2), encoding="utf-8"
    )

    changed = w.ensure_trusted(dry_run=False)
    assert changed is True

    final = json.loads(w.TRUSTED_FOLDERS_PATH.read_text(encoding="utf-8"))
    assert final["c:/some/other/stale/path"] == "TRUST_FOLDER"
    assert final[w._normalized_workspace_path()] == "TRUST_FOLDER"


def test_ensure_settings_json_creates_fresh_file():
    changed = w.ensure_settings_json(dry_run=False)
    assert changed is True
    config = json.loads(w.SETTINGS_PATH.read_text(encoding="utf-8"))
    assert config["mcpServers"][w.SERVER_NAME]["headers"] == {"X-API-Key": "${MCP_API_KEY}"}


def test_ensure_settings_json_dry_run_does_not_write():
    changed = w.ensure_settings_json(dry_run=True)
    assert changed is True
    assert not w.SETTINGS_PATH.exists()


def test_ensure_settings_json_idempotent():
    w.ensure_settings_json(dry_run=False)
    assert w.ensure_settings_json(dry_run=False) is False


def test_ensure_settings_json_preserves_unrelated_servers():
    w.ensure_settings_json(dry_run=False)
    existing = json.loads(w.SETTINGS_PATH.read_text(encoding="utf-8"))
    existing["mcpServers"]["some-other-server"] = {"url": "http://localhost:1234/mcp"}
    w.SETTINGS_PATH.write_text(json.dumps(existing, indent=2), encoding="utf-8")

    changed = w.ensure_settings_json(dry_run=False)
    assert changed is False
    final = json.loads(w.SETTINGS_PATH.read_text(encoding="utf-8"))
    assert "some-other-server" in final["mcpServers"]


def test_run_exits_when_npx_not_found(monkeypatch):
    monkeypatch.setattr(w, "detect_gemini_cli", lambda: Detection("gemini_cli", False, "'npx' not found on PATH"))
    with pytest.raises(SystemExit) as exc:
        w.run(dry_run=False)
    assert exc.value.code == 1


def test_run_dry_run_does_not_resolve_credential_or_launch(monkeypatch):
    monkeypatch.setattr(w, "detect_gemini_cli", lambda: Detection("gemini_cli", True, r"C:\fake\npx.CMD"))

    def boom(*a, **k):
        raise AssertionError("resolve_api_key should not be called during --dry-run")

    monkeypatch.setattr(w, "resolve_api_key", boom)
    launch_calls = []
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: launch_calls.append((a, k)))

    w.run(dry_run=True)

    assert launch_calls == []


def test_run_live_injects_key_only_into_subprocess_env(monkeypatch):
    monkeypatch.setattr(w, "detect_gemini_cli", lambda: Detection("gemini_cli", True, r"C:\fake\npx.CMD"))
    monkeypatch.setattr(w, "resolve_api_key", lambda env_var, **kw: "fake-secret-key")
    monkeypatch.delenv(w.GEMINI_API_KEY_ENV_VAR, raising=False)

    launch_calls = []
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: launch_calls.append((a, k)))

    w.run(dry_run=False)

    assert len(launch_calls) == 1
    args, kwargs = launch_calls[0]
    assert args[0] == ["npx", "@google/gemini-cli"]
    assert kwargs["env"][w.GEMINI_API_KEY_ENV_VAR] == "fake-secret-key"
    assert w.GEMINI_API_KEY_ENV_VAR not in w.os.environ


def test_run_live_sets_cwd_to_workspace_dir_not_project_root(monkeypatch):
    """Regression test for the Goose free-key bypass finding
    (docs/research/findings.md #8): Gemini CLI must never be opened with
    its working directory inside this project, where its own shell/file
    tools could read gated mock data straight off disk instead of going
    through MCP."""
    monkeypatch.setattr(w, "detect_gemini_cli", lambda: Detection("gemini_cli", True, r"C:\fake\npx.CMD"))
    monkeypatch.setattr(w, "resolve_api_key", lambda env_var, **kw: "fake-secret-key")

    launch_calls = []
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: launch_calls.append((a, k)))

    w.run(dry_run=False)

    assert launch_calls[0][1]["cwd"] == w.WORKSPACE_DIR
    assert w.WORKSPACE_DIR.exists()
    cwd_str = str(launch_calls[0][1]["cwd"])
    assert "final_project" not in cwd_str
    assert "MCP-server" not in cwd_str


def test_settings_json_never_contains_project_path_or_secrets():
    """The workspace settings.json must never leak this project's location
    or its demo-key/article data - only a localhost URL and an env-var
    placeholder, per the gated-access design's workspace isolation rules."""
    w.ensure_settings_json(dry_run=False)
    raw = w.SETTINGS_PATH.read_text(encoding="utf-8")
    assert "final_project" not in raw
    assert "MCP-server" not in raw
    assert "demo-free-key" not in raw
    assert "demo-subscriber-key" not in raw
    assert "LEAK-MARKER" not in raw


def test_run_live_keeps_gemini_key_and_demo_key_separate(monkeypatch):
    """Regression test: run()'s api_key parameter (the gated-access demo
    key) and its internal resolve_api_key() result (the real Gemini LLM
    key) used to share the same local variable name - a collision that
    silently discarded the demo key. Both must land correctly and
    separately in the subprocess env."""
    monkeypatch.setattr(w, "detect_gemini_cli", lambda: Detection("gemini_cli", True, r"C:\fake\npx.CMD"))
    monkeypatch.setattr(w, "resolve_api_key", lambda env_var, **kw: "fake-gemini-llm-key")

    launch_calls = []
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: launch_calls.append((a, k)))

    w.run(dry_run=False, api_key="demo-subscriber-key-001")

    env = launch_calls[0][1]["env"]
    assert env[w.GEMINI_API_KEY_ENV_VAR] == "fake-gemini-llm-key"
    assert env[w.DEMO_API_KEY_ENV_VAR] == "demo-subscriber-key-001"
