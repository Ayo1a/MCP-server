"""
Resolves credentials (e.g. a Gemini API key) without ever handing a caller
something it should write into a plaintext config file.

Resolution order:
1. An already-set environment variable - used as-is, no prompt.
2. A previously-stored OS keychain entry (via the `keyring` package -
   Windows Credential Manager / macOS Keychain / Linux Secret Service).
3. An interactive, hidden prompt - only if neither of the above exists.
   The freshly-entered value is stored in the OS keychain for next time
   (never in a file), unless remember=False.

Every launcher module (wire_<client>.py) should resolve credentials through
here instead of calling getpass() itself, so there is exactly one place that
decides where a secret is allowed to live. The one documented exception is
LibreChat: Docker needs the value injected into the container at
`docker compose up` time, not written into .env - see wire_librechat.py and
docs/setup_librechat.md for why, and for what running `docker compose`
manually (outside the launcher) requires instead.
"""

from __future__ import annotations

import getpass
import os

import keyring
import keyring.errors

from mcp_sdk.errors import AuthError

SERVICE_NAME = "mcp_sdk"


def resolve_api_key(env_var: str, *, prompt: str | None = None, remember: bool = True) -> str:
    """Return a credential for `env_var`, resolving it via env -> keychain -> prompt."""
    existing = os.environ.get(env_var)
    if existing:
        return existing

    stored = keyring.get_password(SERVICE_NAME, env_var)
    if stored:
        os.environ[env_var] = stored  # so code that reads the env var directly still works
        return stored

    value = getpass.getpass(
        prompt or f"Enter {env_var} (hidden - never logged or written to a file): "
    ).strip()
    if not value:
        raise AuthError(f"No value entered for {env_var}.")

    os.environ[env_var] = value
    if remember:
        keyring.set_password(SERVICE_NAME, env_var, value)
    return value


def forget_api_key(env_var: str) -> None:
    """Remove a previously-remembered credential from the OS keychain, if any."""
    try:
        keyring.delete_password(SERVICE_NAME, env_var)
    except keyring.errors.PasswordDeleteError:
        pass  # nothing was stored - fine
