"""
LibreChat deployment + MCP server connection (Docker Compose).

Different shape from every other client this launcher manages: LibreChat
isn't a CLI or a library, it's a full self-hosted web app. This module
automates the official quickstart (clone, .env, docker compose up), then
wires in this project's MCP server and a Gemini LLM provider.

Credential handling - the one thing that changed from the old
scripts/setup_librechat.py: the Gemini key is now injected into the "api"
container's environment at `docker compose up` time (resolved via
mcp_sdk.auth: env var -> OS keychain -> hidden prompt), instead of being
written as plaintext into LibreChat's .env file. docker-compose.override.yml
only ever contains the placeholder `${GOOGLE_KEY}` - Compose substitutes it
from whatever process invokes `docker compose`, so the literal secret never
touches disk here. This also means the key is shared by every user of this
LibreChat instance (it's a centrally-configured, multi-user deployment, not
a personal single-user tool) - don't enter a key you don't want shared with
everyone who gets access to this instance.

IMPORTANT: if you ever run `docker compose up` yourself, outside this
launcher, from the LibreChat directory, Compose will NOT have GOOGLE_KEY
available (it isn't in .env or your normal shell), so the api container will
look like a broken/anonymous Gemini endpoint until you provide it yourself,
e.g.:
    PowerShell:  $env:GOOGLE_KEY = "<your key>"; docker compose up -d
    bash:        GOOGLE_KEY="<your key>" docker compose up -d

Gated-access demo key: librechat.yaml's mcpServers entry declares headers:
{"X-API-Key": "${MCP_API_KEY}"} - LibreChat's own documented ${ENV_VAR}
header substitution, resolved from the container's environment. Injected
the same way as GOOGLE_KEY above: a placeholder in docker-compose.override.yml,
the real value only ever set on the `docker compose up` subprocess's env.
This module never runs `docker compose` against an already-running
deployment on its own initiative - applying a docker-compose.override.yml
change to a live instance needs a container recreate, which is the user's
call, not this launcher's.
"""

from __future__ import annotations

import os
import platform
import re
import subprocess
import sys
from pathlib import Path

import yaml

from mcp_sdk.auth import resolve_api_key
from mcp_sdk.launcher.detect import detect_librechat

LIBRECHAT_DIR = Path.home() / "LibreChat"
REPO_URL = "https://github.com/danny-avila/LibreChat.git"
MCP_SERVER_NAME = "internal-system-bridge"
MCP_SERVER_URL = "http://host.docker.internal:9000/mcp"
MCP_SERVER_HOST_PORT = "host.docker.internal:9000"  # allowedAddresses format: no protocol, no path
MODEL = "gemini-3.5-flash"
GOOGLE_KEY_ENV_VAR = "GOOGLE_KEY"  # LibreChat's own .env convention - distinct from GEMINI_API_KEY/GOOGLE_API_KEY used by other clients in this project
DEMO_API_KEY_ENV_VAR = "MCP_API_KEY"  # gated-access demo key, forwarded as a header to mcp_server


def _run(cmd: list[str], **kwargs: object) -> None:
    print(f"$ {' '.join(cmd)}")
    subprocess.run(cmd, check=True, **kwargs)  # type: ignore[arg-type]


def _print_dry_run_plan() -> None:
    print("[dry-run] Docker pre-flight passed. Nothing below will actually be written or started.\n")
    if LIBRECHAT_DIR.exists():
        print(f"  - {LIBRECHAT_DIR} already exists - would reuse it (no clone).")
    else:
        print(f"  - would clone {REPO_URL} -> {LIBRECHAT_DIR}")
    print(f"  - would resolve {GOOGLE_KEY_ENV_VAR} via env var -> OS keychain -> hidden prompt (mcp_sdk.auth);")
    print("    never written to a file")
    print(f"  - would ensure {LIBRECHAT_DIR / '.env'} has ENDPOINTS including 'google' and GOOGLE_MODELS={MODEL}")
    print(f"    ({GOOGLE_KEY_ENV_VAR} itself is NOT written there)")
    print(
        f"  - would ensure {LIBRECHAT_DIR / 'librechat.yaml'} registers mcpServers.{MCP_SERVER_NAME} "
        f"at {MCP_SERVER_URL}"
    )
    print(f"    and allows {MCP_SERVER_HOST_PORT}")
    print(
        f"  - would ensure {LIBRECHAT_DIR / 'docker-compose.override.yml'} mounts librechat.yaml and injects "
        f"{GOOGLE_KEY_ENV_VAR}=${{{GOOGLE_KEY_ENV_VAR}}} and {DEMO_API_KEY_ENV_VAR}=${{{DEMO_API_KEY_ENV_VAR}}} "
        "(placeholders only, no literal secret in the file)"
    )
    if platform.system() == "Linux":
        print("  - (Linux) would add extra_hosts: host.docker.internal:host-gateway to the 'api' service")
    print(f"  - would run: docker compose up -d   (in {LIBRECHAT_DIR}, with {GOOGLE_KEY_ENV_VAR} set only")
    print("    for that subprocess's environment)")


def ensure_cloned() -> None:
    if LIBRECHAT_DIR.exists():
        print(f"{LIBRECHAT_DIR} already exists - skipping clone.")
        return
    _run(["git", "clone", REPO_URL, str(LIBRECHAT_DIR)])


def ensure_env() -> None:
    """Sets non-secret config only. GOOGLE_KEY is deliberately never touched
    here - it's injected at `docker compose up` time instead (see module
    docstring), so this file stays safe to commit/share/back up."""
    env_path = LIBRECHAT_DIR / ".env"
    example_path = LIBRECHAT_DIR / ".env.example"
    if not env_path.exists():
        env_path.write_text(example_path.read_text(encoding="utf-8"), encoding="utf-8")

    lines = env_path.read_text(encoding="utf-8").splitlines()

    def set_or_add(lines: list[str], key: str, value: str) -> list[str]:
        pattern = re.compile(rf"^{re.escape(key)}=")
        for i, line in enumerate(lines):
            if pattern.match(line):
                lines[i] = f"{key}={value}"
                return lines
        return lines + [f"{key}={value}"]

    lines = set_or_add(lines, "GOOGLE_MODELS", MODEL)

    # Preserve whatever else is already enabled rather than overwriting it.
    for i, line in enumerate(lines):
        if line.startswith("ENDPOINTS="):
            endpoints = [e for e in line[len("ENDPOINTS="):].split(",") if e]
            if "google" not in endpoints:
                endpoints.append("google")
            lines[i] = "ENDPOINTS=" + ",".join(endpoints)
            break
    else:
        lines.append("ENDPOINTS=google")

    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def ensure_librechat_yaml() -> None:
    yaml_path = LIBRECHAT_DIR / "librechat.yaml"
    config = {}
    if yaml_path.exists():
        config = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}

    # LibreChat's config schema requires a top-level "version" string - without
    # it, the container fails validation at startup and exits (ZodError).
    config.setdefault("version", "1.3.16")

    mcp_servers = config.setdefault("mcpServers", {})
    mcp_servers[MCP_SERVER_NAME] = {
        "type": "streamable-http",
        "url": MCP_SERVER_URL,
        # Placeholder only - LibreChat's own documented ${ENV_VAR} header
        # substitution resolves this from the container's environment at
        # connect time, so the literal demo key is never written here.
        "headers": {"X-API-Key": f"${{{DEMO_API_KEY_ENV_VAR}}}"},
    }

    # LibreChat blocks MCP servers on private/internal addresses by default
    # (SSRF protection). host.docker.internal must be explicitly exempted
    # here, or the server is rejected with "Domain ... is not allowed".
    mcp_settings = config.setdefault("mcpSettings", {})
    allowed_addresses = mcp_settings.setdefault("allowedAddresses", [])
    if MCP_SERVER_HOST_PORT not in allowed_addresses:
        allowed_addresses.append(MCP_SERVER_HOST_PORT)
    yaml_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")


def ensure_override_yaml() -> None:
    # The base docker-compose.yml doesn't mount librechat.yaml into the
    # container at all - confirmed by reading it. Without this override,
    # LibreChat starts fine but never sees our MCP server config.
    override_path = LIBRECHAT_DIR / "docker-compose.override.yml"
    override = {}
    if override_path.exists():
        override = yaml.safe_load(override_path.read_text(encoding="utf-8")) or {}

    services = override.setdefault("services", {})
    api = services.setdefault("api", {})

    volumes = api.setdefault("volumes", [])
    mount = {"type": "bind", "source": "./librechat.yaml", "target": "/app/librechat.yaml"}
    if mount not in volumes:
        volumes.append(mount)

    # Placeholder only - Compose substitutes this from the environment of
    # whatever process runs `docker compose`, which is why `run()` below sets
    # GOOGLE_KEY on the subprocess's env instead of writing it anywhere.
    # `environment:` also takes precedence over `env_file: .env`, so this
    # wins regardless of whatever sentinel value GOOGLE_KEY has in .env.
    environment = api.setdefault("environment", [])
    for env_var in (GOOGLE_KEY_ENV_VAR, DEMO_API_KEY_ENV_VAR):
        env_entry = f"{env_var}=${{{env_var}}}"
        if env_entry not in environment:
            environment.append(env_entry)

    # Docker Desktop (Windows/Mac) resolves host.docker.internal on its own;
    # native Linux Docker Engine needs this explicit mapping (Docker 20.10+).
    if platform.system() == "Linux":
        extra_hosts = api.setdefault("extra_hosts", [])
        host_gateway_entry = "host.docker.internal:host-gateway"
        if host_gateway_entry not in extra_hosts:
            extra_hosts.append(host_gateway_entry)

    override_path.write_text(yaml.safe_dump(override, sort_keys=False), encoding="utf-8")


def run(*, dry_run: bool = False, api_key: str | None = None) -> None:
    print("LibreChat + internal-system-bridge setup")
    print("-------------------------------------------")

    preflight = detect_librechat()
    if not preflight.installed:
        print(f"Docker isn't ready: {preflight.detail}")
        print("Install/start Docker Desktop (or the Docker Compose plugin on Linux), then try again.")
        sys.exit(1)

    if dry_run:
        _print_dry_run_plan()
        if api_key:
            print(f"[dry-run] would also set {DEMO_API_KEY_ENV_VAR} (gated-access demo key) for that subprocess")
        return

    google_key = resolve_api_key(
        GOOGLE_KEY_ENV_VAR,
        prompt=(
            "Paste your Gemini API key (hidden, from Google AI Studio) - "
            "note this will be shared by every user of this LibreChat instance: "
        ),
    )

    ensure_cloned()
    ensure_env()
    ensure_librechat_yaml()
    ensure_override_yaml()

    print("Starting LibreChat (first run pulls several Docker images, can take a few minutes)...")
    env = {**os.environ, GOOGLE_KEY_ENV_VAR: google_key}
    if api_key:
        env[DEMO_API_KEY_ENV_VAR] = api_key
    _run(["docker", "compose", "up", "-d"], cwd=LIBRECHAT_DIR, env=env)

    print()
    print("Done. Open http://localhost:3080 in a browser.")
    print("One manual step remains: register an account (LibreChat requires a login even")
    print("self-hosted) - then pick the Google endpoint and ask a question that should")
    print("use a tool, e.g. 'Check if the core API is healthy.'")
    print()
    print(
        f"Note: docker-compose.override.yml only ever contains the placeholders ${{{GOOGLE_KEY_ENV_VAR}}} "
        f"and ${{{DEMO_API_KEY_ENV_VAR}}}."
    )
    print("If you run `docker compose` manually (outside this launcher) from that directory,")
    print(f"you must provide both {GOOGLE_KEY_ENV_VAR} and {DEMO_API_KEY_ENV_VAR} yourself, e.g.:")
    print(
        f'  PowerShell:  $env:{GOOGLE_KEY_ENV_VAR} = "<your key>"; '
        f'$env:{DEMO_API_KEY_ENV_VAR} = "<demo key>"; docker compose up -d'
    )
    print(f'  bash:        {GOOGLE_KEY_ENV_VAR}="<your key>" {DEMO_API_KEY_ENV_VAR}="<demo key>" docker compose up -d')


if __name__ == "__main__":
    run(dry_run="--dry-run" in sys.argv)
