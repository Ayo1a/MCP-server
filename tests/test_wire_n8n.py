from __future__ import annotations

import socket

import pytest

from mcp_sdk.launcher import wire_n8n as w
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

    # Closed now - nothing should be listening on this ephemeral port anymore.
    assert w._port_open("127.0.0.1", port) is False


def test_run_exits_when_npx_not_found(monkeypatch):
    monkeypatch.setattr(w, "detect_n8n", lambda: Detection("n8n", False, "'npx' not found on PATH"))
    with pytest.raises(SystemExit) as exc:
        w.run(dry_run=False)
    assert exc.value.code == 1


def test_run_exits_when_venv_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(w, "detect_n8n", lambda: Detection("n8n", True, r"C:\fake\npx.CMD"))
    monkeypatch.setattr(w, "VENV_PYTHON", tmp_path / "no" / "venv" / "here.exe")
    with pytest.raises(SystemExit) as exc:
        w.run(dry_run=False)
    assert exc.value.code == 1


def test_run_never_starts_any_of_the_three_processes(monkeypatch):
    """The whole point of this module: it must never spawn
    core_api_mock/mcp_server/n8n itself, regardless of their up/down state."""
    monkeypatch.setattr(w, "detect_n8n", lambda: Detection("n8n", True, r"C:\fake\npx.CMD"))
    monkeypatch.setattr(w, "_port_open", lambda *a, **k: False)

    import subprocess

    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append((a, k)))
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: calls.append((a, k)))

    w.run(dry_run=False)

    assert calls == []


def test_run_dry_run_does_not_open_browser_even_when_n8n_up(monkeypatch):
    monkeypatch.setattr(w, "detect_n8n", lambda: Detection("n8n", True, r"C:\fake\npx.CMD"))
    monkeypatch.setattr(w, "_port_open", lambda *a, **k: True)

    browser_calls = []
    monkeypatch.setattr(w.webbrowser, "open", lambda url: browser_calls.append(url))

    w.run(dry_run=True)

    assert browser_calls == []


def test_run_live_opens_browser_only_when_n8n_already_up(monkeypatch):
    monkeypatch.setattr(w, "detect_n8n", lambda: Detection("n8n", True, r"C:\fake\npx.CMD"))
    monkeypatch.setattr(w, "_port_open", lambda *a, **k: True)

    browser_calls = []
    monkeypatch.setattr(w.webbrowser, "open", lambda url: browser_calls.append(url))

    w.run(dry_run=False)

    assert browser_calls == [w.N8N_URL]


def test_run_live_does_not_open_browser_when_n8n_down(monkeypatch):
    monkeypatch.setattr(w, "detect_n8n", lambda: Detection("n8n", True, r"C:\fake\npx.CMD"))
    monkeypatch.setattr(w, "_port_open", lambda *a, **k: False)

    browser_calls = []
    monkeypatch.setattr(w.webbrowser, "open", lambda url: browser_calls.append(url))

    w.run(dry_run=False)

    assert browser_calls == []
