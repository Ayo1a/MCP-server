"""
Shared "isolated workspace" folder for the four general-purpose coding
agents this launcher drives: Goose, Gemini CLI, Cursor, VS Code. Each of
these has its own shell/file-reading tools, independent of MCP - a real
manual run on 2026-12-30 showed Goose, started with the free demo key
inside this project's own folder, bypass MCP gating entirely by running
`type src\\core_api_mock\\articles.json` with its own shell tool and reading
every subscriber article straight off disk (see docs/research/findings.md
#8 for the full writeup).

The fix used here: open these four clients in WORKSPACE_DIR, an empty
folder outside this project, instead of this project's own folder. Each
wire_<client>.py that uses it writes only its own MCP config file into
WORKSPACE_DIR - never this project's path, config/demo_keys.json, or
src/core_api_mock/articles.json, and never anything else already in that
folder.

This is explicitly NOT a security boundary. Nothing stops the same agent
from being asked (or deciding on its own) to browse to this project's real
folder and read the same file anyway - moving the starting folder only
removes the bypass from being open and immediately at hand by default. In
a real deployment the gated data and the provider's credentials never
leave the data provider's own server in the first place, so this class of
problem does not arise at all - see docs/research/gated_access_design.md.
"""

from __future__ import annotations

from pathlib import Path

WORKSPACE_DIR = Path.home() / "Documents" / "ai_demo"
