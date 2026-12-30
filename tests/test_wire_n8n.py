from __future__ import annotations

import json
import socket

import pytest

from mcp_sdk.launcher import wire_n8n as w
from mcp_sdk.launcher.detect import Detection


@pytest.fixture(autouse=True)
def _isolated_paths(tmp_path, monkeypatch):
    fake_python = tmp_path / "venv" / "Scripts" / "python.exe"
    fake_python.parent.mkdir(parents=True)
    fake_python.write_text("")
    monkeypatch.setattr(w, "VENV_PYTHON", fake_python)

    fake_bin = tmp_path / "ai_demo_n8n" / "node_modules" / ".bin" / "n8n.cmd"
    fake_bin.parent.mkdir(parents=True)
    fake_bin.write_text("")
    monkeypatch.setattr(w, "N8N_BIN", fake_bin)
    monkeypatch.setattr(w, "N8N_INSTALL_DIR", tmp_path / "ai_demo_n8n")
    monkeypatch.setattr(w, "N8N_DATA_DIR", tmp_path / "ai_demo_n8n" / "data")

    monkeypatch.setattr(w, "WORKSPACE_DIR", tmp_path / "workspace")
    monkeypatch.setattr(w, "WORKFLOW_JSON_PATH", tmp_path / "workspace" / "n8n_workflow.json")
    monkeypatch.setattr(w, "CREDENTIAL_JSON_PATH", tmp_path / "workspace" / "n8n_credential.json")
    return tmp_path


def _up(monkeypatch, *, n8n_installed=True, n8n_port_busy=False):
    monkeypatch.setattr(w, "detect_n8n", lambda: Detection("n8n", True, r"C:\fake\npx.CMD"))
    monkeypatch.setattr(w, "_n8n_installed", lambda: n8n_installed)

    def fake_port_open(host, port, timeout=0.3):
        if port == w.N8N_HOST_PORT[1]:
            return n8n_port_busy
        return True  # core_api_mock / mcp_server both "up"

    monkeypatch.setattr(w, "_port_open", fake_port_open)


def test_port_open_reflects_real_socket_state():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        assert w._port_open("127.0.0.1", port) is True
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


def test_run_exits_with_clear_commands_when_servers_down(monkeypatch, capsys):
    """The explicit new requirement: unlike the old module (which printed
    manual n8n-UI steps regardless), this must actually STOP - with the
    exact commands to start whichever server is down - rather than
    continuing on to n8n-specific steps."""
    monkeypatch.setattr(w, "detect_n8n", lambda: Detection("n8n", True, r"C:\fake\npx.CMD"))
    monkeypatch.setattr(w, "_port_open", lambda host, port, timeout=0.3: False)

    with pytest.raises(SystemExit) as exc:
        w.run(dry_run=False)
    assert exc.value.code == 1

    out = capsys.readouterr().out
    assert "uvicorn src.core_api_mock.main:app" in out
    assert "MCP_TRANSPORT" in out


def test_run_exits_when_n8n_not_installed(monkeypatch, capsys):
    _up(monkeypatch, n8n_installed=False)
    with pytest.raises(SystemExit) as exc:
        w.run(dry_run=False)
    assert exc.value.code == 1
    out = capsys.readouterr().out
    assert f"npm install n8n@{w.N8N_PINNED_VERSION}" in out
    assert str(w.N8N_INSTALL_DIR) in out


def test_run_exits_when_n8n_port_already_busy(monkeypatch):
    _up(monkeypatch, n8n_port_busy=True)
    with pytest.raises(SystemExit) as exc:
        w.run(dry_run=False)
    assert exc.value.code == 1


def test_build_workflow_is_valid_json_with_correct_url():
    workflow = w.build_workflow()
    # Must actually serialize - this is what gets written to disk and fed
    # to the n8n CLI, so this is the same check "valid JSON" means there.
    raw = json.dumps(workflow)
    json.loads(raw)

    mcp_node = next(n for n in workflow["nodes"] if n["type"] == "@n8n/n8n-nodes-langchain.mcpClient")
    assert mcp_node["parameters"]["endpointUrl"] == w.MCP_SERVER_URL
    assert mcp_node["parameters"]["serverTransport"] == "httpStreamable"
    assert mcp_node["parameters"]["authentication"] == "headerAuth"
    assert mcp_node["credentials"]["httpHeaderAuth"]["id"] == w.CREDENTIAL_ID
    assert json.loads(mcp_node["parameters"]["jsonInput"]) == {"id": w.DEFAULT_ARTICLE_ID}

    trigger_node = next(n for n in workflow["nodes"] if n["type"] == "n8n-nodes-base.manualTrigger")
    assert workflow["connections"][trigger_node["name"]]["main"][0][0]["node"] == mcp_node["name"]


def test_build_credential_is_valid_json_with_correct_header_name_and_expression():
    credential = w.build_credential()
    raw = json.dumps(credential)
    json.loads(raw)

    assert len(credential) == 1
    entry = credential[0]
    assert entry["type"] == "httpHeaderAuth"
    assert entry["data"]["name"] == "X-API-Key"
    # An n8n expression (leading "=") referencing the env var by name -
    # never a literal key value.
    assert entry["data"]["value"] == f"={{{{$env.{w.DEMO_API_KEY_ENV_VAR}}}}}"


@pytest.mark.parametrize("api_key", ["demo-free-key-001", "demo-subscriber-key-001", None])
def test_no_real_demo_key_ever_appears_in_generated_files(monkeypatch, api_key):
    """The whole point of the $env-expression design: build_workflow()/
    build_credential() must never contain a literal key, regardless of
    which key (if any) run() is given - it only ever goes into the n8n
    subprocess's own environment, checked separately below."""
    workflow_raw = json.dumps(w.build_workflow())
    credential_raw = json.dumps(w.build_credential())
    for real_key in ("demo-free-key-001", "demo-subscriber-key-001"):
        assert real_key not in workflow_raw
        assert real_key not in credential_raw

    _up(monkeypatch)
    calls = []
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: calls.append((a, k)))

    w.run(dry_run=False, api_key=api_key)

    written_workflow = w.WORKFLOW_JSON_PATH.read_text(encoding="utf-8")
    written_credential = w.CREDENTIAL_JSON_PATH.read_text(encoding="utf-8")
    for real_key in ("demo-free-key-001", "demo-subscriber-key-001"):
        assert real_key not in written_workflow
        assert real_key not in written_credential


def test_dry_run_writes_and_starts_nothing(monkeypatch):
    _up(monkeypatch)
    calls = []
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: calls.append((a, k)))

    w.run(dry_run=True, api_key="demo-subscriber-key-001")

    assert calls == []
    assert not w.WORKFLOW_JSON_PATH.exists()
    assert not w.CREDENTIAL_JSON_PATH.exists()


def test_live_run_imports_credential_then_workflow_then_starts_n8n(monkeypatch):
    _up(monkeypatch)
    calls = []
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: calls.append((a, k)) or _FakeCompleted())

    w.run(dry_run=False, api_key="demo-subscriber-key-001")

    assert len(calls) == 3
    cred_args, cred_kwargs = calls[0]
    assert cred_args[0][1] == "import:credentials"
    assert str(w.CREDENTIAL_JSON_PATH) in cred_args[0][2]

    wf_args, wf_kwargs = calls[1]
    assert wf_args[0][1] == "import:workflow"
    assert str(w.WORKFLOW_JSON_PATH) in wf_args[0][2]

    start_args, start_kwargs = calls[2]
    assert start_args[0][1] == "start"
    assert start_kwargs["env"]["N8N_LISTEN_ADDRESS"] == "127.0.0.1"
    assert start_kwargs["env"]["N8N_HOST"] == "127.0.0.1"
    assert start_kwargs["env"]["N8N_BLOCK_ENV_ACCESS_IN_NODE"] == "false"
    assert start_kwargs["env"]["N8N_USER_FOLDER"] == str(w.N8N_DATA_DIR)
    assert start_kwargs["env"][w.DEMO_API_KEY_ENV_VAR] == "demo-subscriber-key-001"


def test_none_key_really_means_none_even_with_a_leftover_env_var(monkeypatch):
    """Regression test: n8n inherits the whole shell environment, and
    N8N_BLOCK_ENV_ACCESS_IN_NODE=false makes any workflow able to read any
    of it - so a leftover MCP_API_KEY from this shell (e.g. a previous
    client's run) must not leak into n8n's subprocess just because the
    user picked "none" at the launcher menu this time."""
    _up(monkeypatch)
    monkeypatch.setenv(w.DEMO_API_KEY_ENV_VAR, "leftover-key-from-a-previous-run")
    calls = []
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: calls.append((a, k)) or _FakeCompleted())

    w.run(dry_run=False, api_key=None)

    start_args, start_kwargs = calls[2]
    assert start_args[0][1] == "start"
    assert w.DEMO_API_KEY_ENV_VAR not in start_kwargs["env"]


def test_inherited_model_keys_are_scrubbed_from_the_n8n_subprocess(monkeypatch):
    """No model/LLM is in scope for this client at all (see module
    docstring - MCP Client, not MCP Client Tool), so an inherited
    GEMINI_API_KEY/GOOGLE_API_KEY (e.g. left over from a Goose run in the
    same shell) must not become newly readable by any workflow in this
    n8n instance just because N8N_BLOCK_ENV_ACCESS_IN_NODE=false is set
    for it."""
    _up(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "leftover-gemini-key")
    monkeypatch.setenv("GOOGLE_API_KEY", "leftover-google-key")
    calls = []
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: calls.append((a, k)) or _FakeCompleted())

    w.run(dry_run=False, api_key="demo-subscriber-key-001")

    start_args, start_kwargs = calls[2]
    assert "GEMINI_API_KEY" not in start_kwargs["env"]
    assert "GOOGLE_API_KEY" not in start_kwargs["env"]
    assert start_kwargs["env"][w.DEMO_API_KEY_ENV_VAR] == "demo-subscriber-key-001"


def test_repeat_runs_use_the_same_fixed_ids_every_time(monkeypatch):
    """No "does it already exist" check is needed because n8n's own
    import:workflow/import:credentials overwrite a row with a matching ID
    rather than duplicating it (confirmed by hand against a real install -
    see wire_n8n.py's module docstring) - so this only needs to confirm
    the generated IDs are stable across repeated calls, with different
    keys, not freshly randomized each time."""
    first_workflow = w.build_workflow()
    second_workflow = w.build_workflow()
    assert first_workflow["id"] == second_workflow["id"] == w.WORKFLOW_ID

    first_cred = w.build_credential()
    second_cred = w.build_credential()
    assert first_cred[0]["id"] == second_cred[0]["id"] == w.CREDENTIAL_ID

    _up(monkeypatch)
    calls = []
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: calls.append((a, k)) or _FakeCompleted())

    w.run(dry_run=False, api_key="demo-free-key-001")
    first_written_workflow = w.WORKFLOW_JSON_PATH.read_text(encoding="utf-8")
    w.run(dry_run=False, api_key="demo-subscriber-key-001")
    second_written_workflow = w.WORKFLOW_JSON_PATH.read_text(encoding="utf-8")

    # Same workflow content both times (the key is never in it either way) -
    # re-running just re-imports the same fixed-ID row, not a new one.
    assert first_written_workflow == second_written_workflow
    assert len(calls) == 6  # 3 subprocess calls per run, x2 runs


class _FakeCompleted:
    returncode = 0
