"""
One-step LibreChat deployment + MCP server connection (Windows).

Different shape from every other script: LibreChat isn't a CLI or a library,
it's a full self-hosted web app, normally deployed via Docker Compose. This
script automates the official quickstart (clone, .env, docker compose up),
then wires in this project's MCP server and a Gemini LLM provider so the
whole deployment is ready to use, not just installed.

Needs from you: a Gemini API key - the SAME free key already used for
Gemini CLI / Goose / LlamaIndex / LangChain in this project. Unlike those,
this key is written into a shared .env file that ALL of LibreChat's users
will use (this is a centrally-configured, multi-user deployment, not a
personal single-user tool) - don't reuse a key you don't want shared with
everyone who gets access to this LibreChat instance.

What this does:
1. Clones LibreChat (if not already present) to ~/LibreChat.
2. Copies .env.example to .env (only if .env doesn't already exist, so a
   previous customized .env is never overwritten).
3. Sets GOOGLE_KEY to your real API key (not LibreChat's "user_provided"
   sentinel, which would instead ask every individual user for their own
   key), adds "google" to ENDPOINTS if missing, and sets GOOGLE_MODELS.
4. Writes librechat.yaml with our MCP server registered - using
   host.docker.internal instead of 127.0.0.1, since LibreChat runs inside
   a container and 127.0.0.1 there would mean the container itself, not
   this host machine.
5. Writes docker-compose.override.yml to bind-mount librechat.yaml into
   the "api" service at /app/librechat.yaml - the base docker-compose.yml
   does NOT do this by default (confirmed by reading it), so without this
   override LibreChat starts but silently ignores our MCP config.
6. Runs `docker compose up -d` (first run pulls several images - the app,
   MongoDB, etc. - and can take a few minutes).

What this does NOT do: create your LibreChat login. That's a one-time,
unavoidable manual step - LibreChat requires an account even for a
self-hosted instance. Open http://localhost:3080 and register once the
containers are up.
"""

import getpass
import re
import subprocess
import sys
from pathlib import Path

import yaml

LIBRECHAT_DIR = Path.home() / "LibreChat"
REPO_URL = "https://github.com/danny-avila/LibreChat.git"
MCP_SERVER_URL = "http://host.docker.internal:9000/mcp"
MCP_SERVER_HOST_PORT = "host.docker.internal:9000"  # allowedAddresses format: no protocol, no path
MODEL = "gemini-3.5-flash"


def run(cmd: list[str], **kwargs) -> None:
    print(f"$ {' '.join(cmd)}")
    subprocess.run(cmd, check=True, **kwargs)


def ensure_cloned() -> None:
    if LIBRECHAT_DIR.exists():
        print(f"{LIBRECHAT_DIR} already exists - skipping clone.")
        return
    run(["git", "clone", REPO_URL, str(LIBRECHAT_DIR)])


def ensure_env(api_key: str) -> None:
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

    lines = set_or_add(lines, "GOOGLE_KEY", api_key)
    lines = set_or_add(lines, "GOOGLE_MODELS", MODEL)

    # Make sure "google" is in the ENDPOINTS list rather than overwriting
    # whatever else is already enabled there.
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
    mcp_servers["internal-system-bridge"] = {
        "type": "streamable-http",
        "url": MCP_SERVER_URL,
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

    override_path.write_text(yaml.safe_dump(override, sort_keys=False), encoding="utf-8")


def main() -> None:
    print("LibreChat + internal-system-bridge setup")
    print("-------------------------------------------")
    api_key = getpass.getpass(
        "Paste your Gemini API key (hidden, from Google AI Studio) - "
        "note this will be shared by every user of this LibreChat instance: "
    ).strip()
    if not api_key:
        print("No key entered - aborting.")
        sys.exit(1)

    ensure_cloned()
    ensure_env(api_key)
    ensure_librechat_yaml()
    ensure_override_yaml()

    print("Starting LibreChat (first run pulls several Docker images, can take a few minutes)...")
    run(["docker", "compose", "up", "-d"], cwd=LIBRECHAT_DIR)

    print()
    print("Done. Open http://localhost:3080 in a browser.")
    print("One manual step remains: register an account (LibreChat requires a login even")
    print("self-hosted) - then pick the Google endpoint and ask a question that should")
    print("use a tool, e.g. 'Check if the core API is healthy.'")


if __name__ == "__main__":
    main()
