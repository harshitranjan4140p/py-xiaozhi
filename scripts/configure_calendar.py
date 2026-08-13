"""Securely configure a read-only Google Calendar iCal feed."""

from __future__ import annotations

import argparse
from getpass import getpass

from src.mcp.tools.calendar import WindowsCalendarCredentialStore


def main() -> None:
    parser = argparse.ArgumentParser(description="Configure Ren's read-only calendar")
    parser.add_argument("--alias", choices=("main", "school"), default="main")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--remove", action="store_true")
    args = parser.parse_args()
    store = WindowsCalendarCredentialStore()

    if args.status:
        for alias in store.aliases:
            print(f"{alias}: {'Configured' if store.get(alias) else 'Not configured'}")
        return
    if args.remove:
        print("Removed" if store.delete(args.alias) else "No stored calendar was found")
        return

    print(f"Configuring the {args.alias} Google Calendar as read-only.")
    print("Paste Settings > Integrate calendar > Secret address in iCal format.")
    print("Input is hidden because this URL grants private read access.")
    store.set(args.alias, getpass("Secret iCal URL: "))
    print("Saved securely in Windows Credential Manager. Restart Ren AI.")


if __name__ == "__main__":
    main()
