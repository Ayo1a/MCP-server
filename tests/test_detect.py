"""
Shape/contract tests for detect.py, plus one branch test per detector
(found vs. not found) using monkeypatch so results don't depend on what's
actually installed on the machine running the suite.
"""

from __future__ import annotations

from mcp_sdk.launcher import detect


def test_detect_all_covers_every_client_in_order():
    result = detect.detect_all()
    assert list(result.keys()) == list(detect.CLIENTS)


def test_detection_shape_for_each_client():
    result = detect.detect_all()
    for client, d in result.items():
        assert d.client == client
        assert isinstance(d.installed, bool)
        assert isinstance(d.detail, str) and d.detail


def test_always_offered_is_a_subset_of_clients():
    assert detect.ALWAYS_OFFERED <= set(detect.CLIENTS)
    assert detect.ALWAYS_OFFERED == {"gemini_cli", "n8n", "langchain", "llamaindex"}


def test_detect_cursor_found(monkeypatch):
    monkeypatch.setattr(detect.shutil, "which", lambda cmd: r"C:\fake\cursor.CMD" if cmd == "cursor" else None)
    d = detect.detect_cursor()
    assert d.installed is True
    assert d.detail == r"C:\fake\cursor.CMD"


def test_detect_cursor_not_found(monkeypatch):
    monkeypatch.setattr(detect.shutil, "which", lambda cmd: None)
    d = detect.detect_cursor()
    assert d.installed is False


def test_detect_vscode_found_and_not_found(monkeypatch):
    monkeypatch.setattr(detect.shutil, "which", lambda cmd: r"C:\fake\code.CMD" if cmd == "code" else None)
    assert detect.detect_vscode().installed is True

    monkeypatch.setattr(detect.shutil, "which", lambda cmd: None)
    assert detect.detect_vscode().installed is False


def test_detect_goose_prefers_path_over_fallback(monkeypatch):
    monkeypatch.setattr(detect.shutil, "which", lambda cmd: r"C:\fake\goose.exe" if cmd == "goose" else None)
    d = detect.detect_goose()
    assert d.installed is True
    assert d.detail == r"C:\fake\goose.exe"


def test_detect_goose_falls_back_to_known_path(monkeypatch, tmp_path):
    fake_goose = tmp_path / "goose.exe"
    fake_goose.write_text("")
    monkeypatch.setattr(detect.shutil, "which", lambda cmd: None)
    monkeypatch.setattr(detect, "_GOOSE_FALLBACK", fake_goose)
    d = detect.detect_goose()
    assert d.installed is True
    assert d.detail == str(fake_goose)


def test_detect_goose_not_found_anywhere(monkeypatch, tmp_path):
    monkeypatch.setattr(detect.shutil, "which", lambda cmd: None)
    monkeypatch.setattr(detect, "_GOOSE_FALLBACK", tmp_path / "does-not-exist.exe")
    d = detect.detect_goose()
    assert d.installed is False


def test_detect_claude_desktop_found_in_packaged_appdata(monkeypatch, tmp_path):
    packages = tmp_path / "Packages"
    packages.mkdir()
    (packages / "Claude_abc123").mkdir()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    d = detect.detect_claude_desktop()
    assert d.installed is True
    assert "Claude_abc123" in d.detail


def test_detect_claude_desktop_found_in_classic_appdata(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "no-packages-here"))
    classic = tmp_path / "Claude"
    classic.mkdir()
    monkeypatch.setenv("APPDATA", str(tmp_path))

    d = detect.detect_claude_desktop()
    assert d.installed is True
    assert str(classic) in d.detail


def test_detect_claude_desktop_not_found(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "nonexistent-1"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "nonexistent-2"))

    d = detect.detect_claude_desktop()
    assert d.installed is False


def test_detect_librechat_docker_not_ready(monkeypatch):
    def boom(*args, **kwargs):
        raise FileNotFoundError("docker not found")

    monkeypatch.setattr(detect.subprocess, "run", boom)
    d = detect.detect_librechat()
    assert d.installed is False
    assert "Docker not ready" in d.detail


def test_detect_librechat_docker_ready(monkeypatch):
    monkeypatch.setattr(detect.subprocess, "run", lambda *a, **k: None)
    d = detect.detect_librechat()
    assert d.installed is True


def test_detect_gemini_cli_and_n8n_both_key_on_npx(monkeypatch):
    monkeypatch.setattr(detect.shutil, "which", lambda cmd: "/usr/bin/npx" if cmd == "npx" else None)
    assert detect.detect_gemini_cli().installed is True
    assert detect.detect_n8n().installed is True

    monkeypatch.setattr(detect.shutil, "which", lambda cmd: None)
    assert detect.detect_gemini_cli().installed is False
    assert detect.detect_n8n().installed is False


def _block_import(monkeypatch, blocked_name: str) -> None:
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == blocked_name or name.startswith(blocked_name + "."):
            raise ImportError(f"No module named '{blocked_name}' (faked for this test)")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)


def test_detect_langchain_installed():
    # Really installed in this venv (pyproject's "langchain" extra) - no faking needed.
    d = detect.detect_langchain()
    assert d.installed is True
    assert "importable" in d.detail


def test_detect_langchain_not_installed(monkeypatch):
    _block_import(monkeypatch, "langchain_mcp_adapters")
    d = detect.detect_langchain()
    assert d.installed is False
    assert "langchain-mcp-adapters" in d.detail
    assert "pip install" in d.detail


def test_detect_llamaindex_installed():
    # Really installed in this venv (pyproject's "llamaindex" extra) - no faking needed.
    d = detect.detect_llamaindex()
    assert d.installed is True
    assert "importable" in d.detail


def test_detect_llamaindex_not_installed(monkeypatch):
    _block_import(monkeypatch, "llama_index")
    d = detect.detect_llamaindex()
    assert d.installed is False
    assert "llama-index-tools-mcp" in d.detail
    assert "pip install" in d.detail
