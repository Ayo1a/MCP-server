from __future__ import annotations

import yaml
import pytest

from mcp_sdk.launcher import wire_goose as w
from mcp_sdk.launcher.detect import Detection


@pytest.fixture(autouse=True)
def _isolated_path(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "CONFIG_PATH", tmp_path / "config.yaml")
    monkeypatch.setattr(w, "WORKSPACE_DIR", tmp_path / "workspace")
    return tmp_path


def test_ensure_config_creates_fresh_file():
    changed = w.ensure_config(dry_run=False)
    assert changed is True
    config = yaml.safe_load(w.CONFIG_PATH.read_text(encoding="utf-8"))
    assert config["active_provider"] == "google"
    assert config["providers"]["google"]["model"] == w.MODEL
    extension = config["extensions"][w.EXTENSION_NAME]
    assert extension["uri"] == w.MCP_SERVER_URL
    assert extension["headers"] == {"X-API-Key": "${MCP_API_KEY}"}
    assert extension["env_keys"] == [w.DEMO_API_KEY_ENV_VAR]


def test_ensure_config_dry_run_does_not_write():
    changed = w.ensure_config(dry_run=True)
    assert changed is True
    assert not w.CONFIG_PATH.exists()


def test_ensure_config_idempotent():
    w.ensure_config(dry_run=False)
    assert w.ensure_config(dry_run=False) is False


def test_config_never_contains_project_path_or_secrets():
    """config.yaml must never leak this project's location or its
    demo-key/article data - only a localhost URL and an env-var
    placeholder, per the gated-access design's workspace isolation rules."""
    w.ensure_config(dry_run=False)
    raw = w.CONFIG_PATH.read_text(encoding="utf-8")
    assert "final_project" not in raw
    assert "MCP-server" not in raw
    assert "demo-free-key" not in raw
    assert "demo-subscriber-key" not in raw
    assert "LEAK-MARKER" not in raw


def test_ensure_config_preserves_unrelated_entries():
    w.ensure_config(dry_run=False)
    existing = yaml.safe_load(w.CONFIG_PATH.read_text(encoding="utf-8"))
    existing["providers"]["openai"] = {"enabled": True, "model": "gpt-5"}
    existing["extensions"]["some-other-tool"] = {"enabled": True, "type": "stdio"}
    w.CONFIG_PATH.write_text(yaml.safe_dump(existing, sort_keys=False), encoding="utf-8")

    changed = w.ensure_config(dry_run=False)
    assert changed is False

    final = yaml.safe_load(w.CONFIG_PATH.read_text(encoding="utf-8"))
    assert "openai" in final["providers"]
    assert "some-other-tool" in final["extensions"]


def test_run_exits_when_goose_not_detected(monkeypatch):
    monkeypatch.setattr(w, "detect_goose", lambda: Detection("goose", False, "not found"))
    with pytest.raises(SystemExit) as exc:
        w.run(dry_run=False)
    assert exc.value.code == 1


def test_run_dry_run_does_not_resolve_credential_or_launch(monkeypatch):
    monkeypatch.setattr(w, "detect_goose", lambda: Detection("goose", True, r"C:\fake\goose.exe"))

    def boom(*a, **k):
        raise AssertionError("resolve_api_key should not be called during --dry-run")

    monkeypatch.setattr(w, "resolve_api_key", boom)
    launch_calls = []
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: launch_calls.append((a, k)))

    w.run(dry_run=True)

    assert launch_calls == []


def test_run_live_injects_key_only_into_subprocess_env(monkeypatch):
    monkeypatch.setattr(w, "detect_goose", lambda: Detection("goose", True, r"C:\fake\goose.exe"))
    monkeypatch.setattr(w, "resolve_api_key", lambda env_var, **kw: "fake-secret-key")
    monkeypatch.delenv(w.GOOGLE_API_KEY_ENV_VAR, raising=False)

    launch_calls = []
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: launch_calls.append((a, k)))

    w.run(dry_run=False)

    assert len(launch_calls) == 1
    args, kwargs = launch_calls[0]
    assert args[0] == [r"C:\fake\goose.exe", "session"]
    assert kwargs["env"][w.GOOGLE_API_KEY_ENV_VAR] == "fake-secret-key"
    # Never persisted to the real process environment (no setx replacement either).
    assert w.GOOGLE_API_KEY_ENV_VAR not in w.os.environ


def test_run_live_sets_cwd_to_workspace_dir_not_project_root(monkeypatch):
    """Regression test for the Goose free-key bypass finding
    (docs/research/findings.md #8): a real manual run showed Goose, started
    with its working directory inside this project, using its own shell
    tool to read src/core_api_mock/articles.json straight off disk and
    answer with subscriber-only facts despite using the free key. `goose
    session`'s cwd must be WORKSPACE_DIR, never this project's folder."""
    monkeypatch.setattr(w, "detect_goose", lambda: Detection("goose", True, r"C:\fake\goose.exe"))
    monkeypatch.setattr(w, "resolve_api_key", lambda env_var, **kw: "fake-secret-key")

    launch_calls = []
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: launch_calls.append((a, k)))

    w.run(dry_run=False)

    assert launch_calls[0][1]["cwd"] == w.WORKSPACE_DIR
    assert w.WORKSPACE_DIR.exists()
    cwd_str = str(launch_calls[0][1]["cwd"])
    assert "final_project" not in cwd_str
    assert "MCP-server" not in cwd_str


def test_run_live_keeps_gemini_key_and_demo_key_separate(monkeypatch):
    """Regression test: run()'s api_key parameter (the gated-access demo
    key) and its internal resolve_api_key() result (the real Gemini LLM
    key) used to share the same local variable name - a collision that
    silently discarded the demo key. Both must land correctly and
    separately in the subprocess env."""
    monkeypatch.setattr(w, "detect_goose", lambda: Detection("goose", True, r"C:\fake\goose.exe"))
    monkeypatch.setattr(w, "resolve_api_key", lambda env_var, **kw: "fake-gemini-llm-key")

    launch_calls = []
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: launch_calls.append((a, k)))

    w.run(dry_run=False, api_key="demo-subscriber-key-001")

    env = launch_calls[0][1]["env"]
    assert env[w.GOOGLE_API_KEY_ENV_VAR] == "fake-gemini-llm-key"
    assert env[w.DEMO_API_KEY_ENV_VAR] == "demo-subscriber-key-001"
