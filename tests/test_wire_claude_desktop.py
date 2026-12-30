from __future__ import annotations

import json

import pytest

from mcp_sdk.launcher import wire_claude_desktop as w
from mcp_sdk.launcher.detect import Detection


@pytest.fixture(autouse=True)
def _isolated_paths(tmp_path, monkeypatch):
    """Every test gets its own manifest.json / venv python, never the real repo's."""
    monkeypatch.setattr(w, "MANIFEST_PATH", tmp_path / "manifest.json")
    fake_python = tmp_path / "venv" / "Scripts" / "python.exe"
    fake_python.parent.mkdir(parents=True)
    fake_python.write_text("")
    monkeypatch.setattr(w, "VENV_PYTHON", fake_python)
    return tmp_path


def test_ensure_manifest_creates_fresh_file(_isolated_paths):
    changed = w.ensure_manifest(dry_run=False)
    assert changed is True
    manifest = json.loads(w.MANIFEST_PATH.read_text(encoding="utf-8"))
    assert manifest["server"]["mcp_config"]["command"] == str(w.VENV_PYTHON)
    assert manifest["name"] == w.SERVER_NAME
    assert manifest["user_config"][w.USER_CONFIG_KEY]["sensitive"] is True
    assert manifest["server"]["mcp_config"]["env"] == {
        w.DEMO_API_KEY_ENV_VAR: f"${{user_config.{w.USER_CONFIG_KEY}}}"
    }


def test_ensure_manifest_dry_run_does_not_write(_isolated_paths):
    changed = w.ensure_manifest(dry_run=True)
    assert changed is True
    assert not w.MANIFEST_PATH.exists()


def test_ensure_manifest_idempotent_on_second_call(_isolated_paths):
    w.ensure_manifest(dry_run=False)
    changed = w.ensure_manifest(dry_run=False)
    assert changed is False


def test_ensure_manifest_self_heals_stale_command_path(_isolated_paths):
    stale = {
        "manifest_version": "0.3",
        "name": w.SERVER_NAME,
        "version": "1.0.0",
        "description": "custom description the user wrote",
        "author": {"name": "SomeoneElse"},
        "server": {
            "type": "python",
            "entry_point": "src/mcp_server/main.py",
            "mcp_config": {
                "command": "C:\\old\\stale\\path\\python.exe",
                "args": ["${__dirname}/src/mcp_server/main.py"],
            },
        },
    }
    w.MANIFEST_PATH.write_text(json.dumps(stale, indent=2), encoding="utf-8")

    changed = w.ensure_manifest(dry_run=False)
    assert changed is True

    fixed = json.loads(w.MANIFEST_PATH.read_text(encoding="utf-8"))
    assert fixed["server"]["mcp_config"]["command"] == str(w.VENV_PYTHON)
    # User-customizable fields survive untouched.
    assert fixed["author"] == {"name": "SomeoneElse"}
    assert fixed["description"] == "custom description the user wrote"

    # And it's idempotent from here on.
    assert w.ensure_manifest(dry_run=False) is False


def test_run_exits_when_claude_desktop_not_detected(monkeypatch, _isolated_paths):
    monkeypatch.setattr(w, "detect_claude_desktop", lambda: Detection("claude_desktop", False, "not found"))
    with pytest.raises(SystemExit) as exc:
        w.run(dry_run=False)
    assert exc.value.code == 1
    assert not w.MANIFEST_PATH.exists()


def test_run_exits_when_venv_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(w, "detect_claude_desktop", lambda: Detection("claude_desktop", True, "found"))
    monkeypatch.setattr(w, "MANIFEST_PATH", tmp_path / "manifest.json")
    monkeypatch.setattr(w, "VENV_PYTHON", tmp_path / "no" / "venv" / "here.exe")
    with pytest.raises(SystemExit) as exc:
        w.run(dry_run=False)
    assert exc.value.code == 1


def test_run_dry_run_does_not_open_explorer(monkeypatch, _isolated_paths):
    monkeypatch.setattr(w, "detect_claude_desktop", lambda: Detection("claude_desktop", True, "found"))
    monkeypatch.setattr(w, "_validate_manifest", lambda: None)

    opened = []
    monkeypatch.setattr(w.os, "startfile", lambda path: opened.append(path))

    w.run(dry_run=True)

    assert opened == []
    assert w.MANIFEST_PATH.exists() is False


def test_run_live_prints_the_chosen_key_for_claude_desktops_own_prompt(monkeypatch, _isolated_paths, capsys):
    monkeypatch.setattr(w, "detect_claude_desktop", lambda: Detection("claude_desktop", True, "found"))
    monkeypatch.setattr(w, "_validate_manifest", lambda: None)
    monkeypatch.setattr(w.os, "startfile", lambda path: None)

    w.run(dry_run=False, api_key="demo-subscriber-key-001")

    out = capsys.readouterr().out
    assert "demo-subscriber-key-001" in out


def test_run_live_with_no_key_tells_user_to_skip_the_prompt(monkeypatch, _isolated_paths, capsys):
    monkeypatch.setattr(w, "detect_claude_desktop", lambda: Detection("claude_desktop", True, "found"))
    monkeypatch.setattr(w, "_validate_manifest", lambda: None)
    monkeypatch.setattr(w.os, "startfile", lambda path: None)

    w.run(dry_run=False, api_key=None)

    out = capsys.readouterr().out
    assert "free tier" in out
