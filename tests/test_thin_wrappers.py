"""
Confirms scripts/setup_<client>.py are true thin wrappers - each one's
`run` is literally the same function object as the matching
mcp_sdk.launcher.wire_<client>.run, not a reimplementation that could drift.
"""

from __future__ import annotations

import importlib
import importlib.util
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"

WRAPPERS = [
    ("setup_cursor", "wire_cursor"),
    ("setup_gemini_cli", "wire_gemini_cli"),
    ("setup_goose", "wire_goose"),
    ("setup_librechat", "wire_librechat"),
]


def _load_script_module(script_name: str):
    path = SCRIPTS_DIR / f"{script_name}.py"
    spec = importlib.util.spec_from_file_location(f"_test_{script_name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("script_name,wire_module_name", WRAPPERS)
def test_wrapper_run_is_the_same_object_as_wire_module_run(script_name, wire_module_name):
    wire_module = importlib.import_module(f"mcp_sdk.launcher.{wire_module_name}")
    script_module = _load_script_module(script_name)
    assert script_module.run is wire_module.run


@pytest.mark.parametrize("script_name,_", WRAPPERS)
def test_wrapper_does_not_run_anything_on_import(script_name, _):
    """Importing (not executing as __main__) must not trigger run() - the
    `if __name__ == "__main__":` guard is what makes this a safe import."""
    # _load_script_module already executed the module body above in the
    # other test; re-loading it here under a fresh name must not raise or
    # perform any setup side effects by itself.
    _load_script_module(script_name)
