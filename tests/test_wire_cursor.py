from __future__ import annotations

import base64
import json

import pytest

from mcp_sdk.launcher import wire_cursor as w
from mcp_sdk.launcher.detect import Detection


def test_build_deeplink_matches_known_good_value():
    # Regression test against the exact deeplink the old hardcoded
    # scripts/setup_cursor.py used, confirmed by decoding it once.
    deeplink = w._build_deeplink()
    assert deeplink.startswith("cursor://anysphere.cursor-deeplink/mcp/install?name=internal-system-bridge&config=")
    config_b64 = deeplink.split("config=", 1)[1]
    decoded = json.loads(base64.b64decode(config_b64).decode("utf-8"))
    assert decoded == {"url": w.MCP_SERVER_URL}


def test_run_exits_when_cursor_not_detected(monkeypatch):
    monkeypatch.setattr(w, "detect_cursor", lambda: Detection("cursor", False, "not found"))
    with pytest.raises(SystemExit) as exc:
        w.run(dry_run=False)
    assert exc.value.code == 1


def test_run_dry_run_does_not_open_anything(monkeypatch):
    monkeypatch.setattr(w, "detect_cursor", lambda: Detection("cursor", True, r"C:\fake\cursor.CMD"))

    subprocess_calls = []
    browser_calls = []
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: subprocess_calls.append((a, k)))
    monkeypatch.setattr(w.webbrowser, "open", lambda url: browser_calls.append(url))

    w.run(dry_run=True)

    assert subprocess_calls == []
    assert browser_calls == []


def test_run_live_opens_cursor_and_deeplink(monkeypatch):
    monkeypatch.setattr(w, "detect_cursor", lambda: Detection("cursor", True, r"C:\fake\cursor.CMD"))

    subprocess_calls = []
    browser_calls = []
    monkeypatch.setattr(w.subprocess, "run", lambda *a, **k: subprocess_calls.append((a, k)))
    monkeypatch.setattr(w.webbrowser, "open", lambda url: browser_calls.append(url))

    w.run(dry_run=False)

    assert len(subprocess_calls) == 1
    assert subprocess_calls[0][0][0] == ["cursor", str(w.PROJECT_ROOT)]
    assert len(browser_calls) == 1
    assert browser_calls[0] == w._build_deeplink()
