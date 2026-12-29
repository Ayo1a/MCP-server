"""
DEPRECATED - use `python -m mcp_sdk.launcher` instead and pick LibreChat
from the menu. Kept only so the old direct invocation still works;
delegates straight to mcp_sdk.launcher.wire_librechat.run().
"""

import sys

from mcp_sdk.launcher.wire_librechat import run

if __name__ == "__main__":
    print("NOTE: scripts/setup_librechat.py is deprecated - use `python -m mcp_sdk.launcher` instead.")
    print()
    run(dry_run="--dry-run" in sys.argv)
