from __future__ import annotations

import socket
import subprocess

import pytest

from mcp_sdk.launcher import wire_llamaindex as w
from mcp_sdk.launcher.detect import Detection


@pytest.fixture(autouse=True)
def _fake_venv(tmp_path, monkeypatch):
    fake_python = tmp_path / "venv" / "Scripts" / "python.exe"
    fake_python.parent.mkdir(parents=True)
    fake_python.write_text("")
    monkeypatch.setattr(w, "VENV_PYTHON", fake_python)
    return tmp_path


def test_port_open_reflects_real_socket_state():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        assert w._port_open("127.0.0.1", port) is True

    assert w._port_open("127.0.0.1", port) is False


def test_run_exits_when_llamaindex_not_installed(monkeypatch):
    monkeypatch.setattr(
        w, "detect_llamaindex", lambda: Detection("llamaindex", False, "not installed")
    )
    with pytest.raises(SystemExit) as exc:
        w.run(dry_run=False)
    assert exc.value.code == 1


def test_run_exits_when_venv_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(w, "detect_llamaindex", lambda: Detection("llamaindex", True, "ok"))
    monkeypatch.setattr(w, "VENV_PYTHON", tmp_path / "no" / "venv" / "here.exe")
    with pytest.raises(SystemExit) as exc:
        w.run(dry_run=False)
    assert exc.value.code == 1


def test_run_never_starts_the_script_when_servers_down(monkeypatch):
    """The whole point of this module: it must never spawn core_api_mock or
    mcp_server itself (same reasoning as wire_n8n.py), regardless of state."""
    monkeypatch.setattr(w, "detect_llamaindex", lambda: Detection("llamaindex", True, "ok"))
    monkeypatch.setattr(w, "_port_open", lambda *a, **k: False)

    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append((a, k)))

    w.run(dry_run=False)

    assert calls == []


def test_run_dry_run_does_not_launch_script_even_when_servers_up(monkeypatch):
    monkeypatch.setattr(w, "detect_llamaindex", lambda: Detection("llamaindex", True, "ok"))
    monkeypatch.setattr(w, "_port_open", lambda *a, **k: True)

    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append((a, k)))

    w.run(dry_run=True)

    assert calls == []


def test_run_live_launches_script_only_when_both_servers_up(monkeypatch):
    monkeypatch.setattr(w, "detect_llamaindex", lambda: Detection("llamaindex", True, "ok"))
    monkeypatch.setattr(w, "_port_open", lambda *a, **k: True)

    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append((a, k)))

    w.run(dry_run=False, api_key="demo-free-key-001")

    assert len(calls) == 1
    args, kwargs = calls[0]
    assert str(w.VENV_PYTHON) in args[0]
    assert str(w.SETUP_SCRIPT) in args[0]
    assert kwargs["env"]["MCP_DEMO_API_KEY"] == "demo-free-key-001"


def test_run_live_does_not_launch_script_when_a_server_down(monkeypatch):
    monkeypatch.setattr(w, "detect_llamaindex", lambda: Detection("llamaindex", True, "ok"))
    monkeypatch.setattr(w, "_port_open", lambda host, port, **k: port == 9000)

    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append((a, k)))

    w.run(dry_run=False)

    assert calls == []


def test_run_without_api_key_does_not_set_env_var(monkeypatch):
    monkeypatch.setattr(w, "detect_llamaindex", lambda: Detection("llamaindex", True, "ok"))
    monkeypatch.setattr(w, "_port_open", lambda *a, **k: True)

    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append((a, k)))

    w.run(dry_run=False, api_key=None)

    assert len(calls) == 1
    _, kwargs = calls[0]
    assert "MCP_DEMO_API_KEY" not in kwargs["env"]
