"""
DEPRECATED - use `python -m mcp_sdk.launcher` instead and pick Gemini CLI
from the menu. Kept only so the old direct invocation still works;
delegates straight to mcp_sdk.launcher.wire_gemini_cli.run().
"""

import sys

from mcp_sdk.launcher.wire_gemini_cli import run

if __name__ == "__main__":
    print("NOTE: scripts/setup_gemini_cli.py is deprecated - use `python -m mcp_sdk.launcher` instead.")
    print()
    run(dry_run="--dry-run" in sys.argv)
