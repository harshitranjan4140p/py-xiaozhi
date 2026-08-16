"""Pretty Viewer for Ren AI Session Audit Log.

Reads .runtime/session_audit.log and displays the most recent interaction steps,
tool calls, background delegations, and spoken replies in a colorized CLI view.
"""

from __future__ import annotations

import sys
from pathlib import Path


def main():
    log_path = Path.cwd() / ".runtime" / "session_audit.log"
    if not log_path.exists():
        print("No session audit log found at .runtime/session_audit.log")
        return

    content = log_path.read_text(encoding="utf-8", errors="replace")
    blocks = content.split("---------------------------------------------------------------------------")

    limit = 20
    if len(sys.argv) > 1:
        try:
            limit = int(sys.argv[1])
        except ValueError:
            pass

    recent_blocks = [b.strip() for b in blocks if b.strip()][-limit:]

    print("=" * 80)
    print(f" REN AI SESSION AUDIT LOG (Last {len(recent_blocks)} Steps)")
    print("=" * 80)

    for block in recent_blocks:
        first_line = block.split("\n")[0]
        if "[USER_SPEECH]" in first_line:
            print(f"\033[92m{block}\033[0m\n")
        elif "[TOOL_CALL]" in first_line or "[TOOL_SUCCESS]" in first_line:
            print(f"\033[96m{block}\033[0m\n")
        elif "[TASK_COMPLETED]" in first_line or "[TIMER_EXPIRED]" in first_line:
            print(f"\033[93m{block}\033[0m\n")
        elif "[TOOL_ERROR]" in first_line:
            print(f"\033[91m{block}\033[0m\n")
        else:
            print(f"{block}\n")

    print("=" * 80)


if __name__ == "__main__":
    main()
