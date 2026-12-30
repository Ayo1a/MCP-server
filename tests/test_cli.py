from __future__ import annotations

import importlib

import pytest

from mcp_sdk.launcher import cli
from mcp_sdk.launcher.detect import CLIENTS


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize("chosen_input", ["f", "s", "n"])
def test_dispatch_passes_the_chosen_demo_key_to_every_client(monkeypatch, client, chosen_input):
    """Regression test for the bug a real manual run found: cli.py used to
    special-case n8n to always pass api_key=None, regardless of what the
    user picked at the menu, silently dropping the subscriber key. This
    goes through the real _dispatch() - the same function main() calls -
    for all 9 clients, confirming the key the user types at the prompt is
    exactly what reaches that client's wire_<client>.run()."""
    monkeypatch.setattr("builtins.input", lambda prompt="": chosen_input)

    module = importlib.import_module(f"mcp_sdk.launcher.wire_{client}")
    received: dict[str, object] = {}

    def fake_run(*, dry_run: bool = False, api_key: str | None = None) -> None:
        received["dry_run"] = dry_run
        received["api_key"] = api_key

    monkeypatch.setattr(module, "run", fake_run)

    cli._dispatch(client, dry_run=False)

    expected = {"f": "demo-free-key-001", "s": "demo-subscriber-key-001", "n": None}[chosen_input]
    assert received["api_key"] == expected
    assert received["dry_run"] is False
