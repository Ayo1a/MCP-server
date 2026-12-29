from __future__ import annotations

import yaml
import pytest

from mcp_sdk.launcher import wire_librechat as w
from mcp_sdk.launcher.detect import Detection


@pytest.fixture(autouse=True)
def _isolated_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "LIBRECHAT_DIR", tmp_path)
    (tmp_path / ".env.example").write_text("ENDPOINTS=openai\nGOOGLE_KEY=user_provided\n", encoding="utf-8")
    return tmp_path


def test_ensure_env_adds_google_endpoint_and_model_without_touching_key(_isolated_dir):
    w.ensure_env()
    lines = (_isolated_dir / ".env").read_text(encoding="utf-8").splitlines()
    assert "ENDPOINTS=openai,google" in lines
    assert f"GOOGLE_MODELS={w.MODEL}" in lines
    # The secret sentinel from .env.example is left exactly as-is.
    assert "GOOGLE_KEY=user_provided" in lines


def test_ensure_env_idempotent(_isolated_dir):
    w.ensure_env()
    first = (_isolated_dir / ".env").read_text(encoding="utf-8")
    w.ensure_env()
    second = (_isolated_dir / ".env").read_text(encoding="utf-8")
    assert first == second


def test_ensure_librechat_yaml_idempotent_and_preserves_other_servers(_isolated_dir):
    w.ensure_librechat_yaml()
    yaml_path = _isolated_dir / "librechat.yaml"
    config = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    config["mcpServers"]["some-other-server"] = {"type": "stdio", "command": "foo"}
    yaml_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")

    w.ensure_librechat_yaml()
    final = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    assert "some-other-server" in final["mcpServers"]
    assert final["mcpServers"][w.MCP_SERVER_NAME]["url"] == w.MCP_SERVER_URL
    assert final["mcpServers"][w.MCP_SERVER_NAME]["headers"] == {"X-API-Key": "${MCP_API_KEY}"}
    assert w.MCP_SERVER_HOST_PORT in final["mcpSettings"]["allowedAddresses"]
    # Appending twice doesn't duplicate the allowed address.
    w.ensure_librechat_yaml()
    final2 = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    assert final2["mcpSettings"]["allowedAddresses"].count(w.MCP_SERVER_HOST_PORT) == 1


def test_ensure_override_yaml_injects_placeholder_only_no_secret(_isolated_dir):
    w.ensure_override_yaml()
    override = yaml.safe_load((_isolated_dir / "docker-compose.override.yml").read_text(encoding="utf-8"))
    api = override["services"]["api"]
    assert f"{w.GOOGLE_KEY_ENV_VAR}=${{{w.GOOGLE_KEY_ENV_VAR}}}" in api["environment"]
    assert f"{w.DEMO_API_KEY_ENV_VAR}=${{{w.DEMO_API_KEY_ENV_VAR}}}" in api["environment"]
    assert {"type": "bind", "source": "./librechat.yaml", "target": "/app/librechat.yaml"} in api["volumes"]


def test_ensure_override_yaml_idempotent(_isolated_dir):
    w.ensure_override_yaml()
    first = (_isolated_dir / "docker-compose.override.yml").read_text(encoding="utf-8")
    w.ensure_override_yaml()
    second = (_isolated_dir / "docker-compose.override.yml").read_text(encoding="utf-8")
    assert first == second


def test_ensure_override_yaml_adds_extra_hosts_on_linux_only(_isolated_dir, monkeypatch):
    monkeypatch.setattr(w.platform, "system", lambda: "Linux")
    w.ensure_override_yaml()
    override = yaml.safe_load((_isolated_dir / "docker-compose.override.yml").read_text(encoding="utf-8"))
    assert "host.docker.internal:host-gateway" in override["services"]["api"]["extra_hosts"]


def test_ensure_override_yaml_no_extra_hosts_on_windows(_isolated_dir, monkeypatch):
    monkeypatch.setattr(w.platform, "system", lambda: "Windows")
    w.ensure_override_yaml()
    override = yaml.safe_load((_isolated_dir / "docker-compose.override.yml").read_text(encoding="utf-8"))
    assert "extra_hosts" not in override["services"]["api"]


def test_run_exits_when_docker_not_ready(monkeypatch):
    monkeypatch.setattr(w, "detect_librechat", lambda: Detection("librechat", False, "Docker not ready: boom"))
    with pytest.raises(SystemExit) as exc:
        w.run(dry_run=False)
    assert exc.value.code == 1


def test_run_dry_run_touches_nothing(monkeypatch, _isolated_dir):
    monkeypatch.setattr(w, "detect_librechat", lambda: Detection("librechat", True, "ready"))

    def boom(*a, **k):
        raise AssertionError("resolve_api_key should not be called during --dry-run")

    monkeypatch.setattr(w, "resolve_api_key", boom)
    subprocess_calls = []
    monkeypatch.setattr(w, "_run", lambda *a, **k: subprocess_calls.append((a, k)))

    w.run(dry_run=True)

    assert subprocess_calls == []
    assert not (_isolated_dir / ".env").exists()
    assert not (_isolated_dir / "librechat.yaml").exists()


def test_run_live_injects_key_only_into_subprocess_env(monkeypatch, _isolated_dir):
    monkeypatch.setattr(w, "detect_librechat", lambda: Detection("librechat", True, "ready"))
    monkeypatch.setattr(w, "resolve_api_key", lambda env_var, **kw: "fake-secret-key")
    monkeypatch.delenv(w.GOOGLE_KEY_ENV_VAR, raising=False)

    launch_calls = []
    monkeypatch.setattr(w, "_run", lambda cmd, **k: launch_calls.append((cmd, k)))

    w.run(dry_run=False)

    assert len(launch_calls) == 1
    cmd, kwargs = launch_calls[0]
    assert cmd == ["docker", "compose", "up", "-d"]
    assert kwargs["env"][w.GOOGLE_KEY_ENV_VAR] == "fake-secret-key"
    assert w.GOOGLE_KEY_ENV_VAR not in w.os.environ
    # And the files on disk never contain the literal secret.
    override_text = (_isolated_dir / "docker-compose.override.yml").read_text(encoding="utf-8")
    assert "fake-secret-key" not in override_text
    env_text = (_isolated_dir / ".env").read_text(encoding="utf-8")
    assert "fake-secret-key" not in env_text


def test_run_live_keeps_gemini_key_and_demo_key_separate(monkeypatch, _isolated_dir):
    """Regression test: run()'s api_key parameter (the gated-access demo
    key) and its internal resolve_api_key() result (the real Gemini LLM
    key) used to share the same local variable name - a collision that
    silently discarded the demo key. Both must land correctly and
    separately in the `docker compose up` subprocess's env."""
    monkeypatch.setattr(w, "detect_librechat", lambda: Detection("librechat", True, "ready"))
    monkeypatch.setattr(w, "resolve_api_key", lambda env_var, **kw: "fake-gemini-llm-key")

    launch_calls = []
    monkeypatch.setattr(w, "_run", lambda cmd, **k: launch_calls.append((cmd, k)))

    w.run(dry_run=False, api_key="demo-subscriber-key-001")

    env = launch_calls[0][1]["env"]
    assert env[w.GOOGLE_KEY_ENV_VAR] == "fake-gemini-llm-key"
    assert env[w.DEMO_API_KEY_ENV_VAR] == "demo-subscriber-key-001"
