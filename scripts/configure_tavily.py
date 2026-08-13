"""Configure Tavily without writing its API key to a file."""

from __future__ import annotations

import argparse
import sys
from getpass import getpass

from src.mcp.tools.web_access.tavily import WindowsTavilyCredentialStore


def main() -> None:
    parser = argparse.ArgumentParser(description="Configure Ren's Tavily web access")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--remove", action="store_true")
    parser.add_argument("--stdin", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    store = WindowsTavilyCredentialStore()

    if args.status:
        print("Configured" if store.get() else "Not configured")
        return
    if args.remove:
        print("Removed" if store.delete() else "No stored Tavily key was found")
        return

    if args.stdin:
        key = sys.stdin.read()
    else:
        print("Paste a Tavily API key. Input is hidden and stored in Windows Credential Manager.")
        key = getpass("Tavily API key: ")
    store.set(key)
    print("Saved securely. Restart Ren AI to use Tavily search and advanced extraction.")


if __name__ == "__main__":
    main()
