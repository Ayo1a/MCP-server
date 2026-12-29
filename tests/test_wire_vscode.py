from __future__ import annotations

import json

import pytest

from mcp_sdk.launcher import wire_vscode as w
from mcp_sdk.launcher.detect import Detection


@pytest.fixture(autouse=True)
def _isolated_path(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "MCP_JSON_PATH", tmp_path / "mcp.json")
    return tmp_path


def test_ensure_mcp_json_creates_fresh_file():
    changed = w.ensure_mcp_json(dry_run=False)
    assert changed is True
    config = json.loads(w.MCP_JSON_PATH.read_text(encoding="utf-8"))
    assert config == {"servers": {w.SERVER_NAME: {"type": "http", "url": w.MCP_SERVER_URL}}}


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
    existing["servers"]["some-other-server"] = {"type": "http", "url": "http://localhost:1234/mcp"}
    w.MCP_JSON_PATH.write_text(json.dumps(existing, indent=2), encoding="utf-8")

    changed = w.ensure_mcp_json(dry_run=False)
    assert changed is False

    final = json.loads(w.MCP_JSON_PATH.read_text(encoding="utf-8"))
    assert "some-other-server" in final["servers"]
    assert final["servers"][w.SERVER_NAME] == {"type": "http", "url": w.MCP_SERVER_URL}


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
