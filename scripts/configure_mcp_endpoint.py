"""Configure Ren's XiaoZhi MCP endpoint without putting its token in a file."""

from __future__ import annotations

import argparse
from getpass import getpass

from src.mcp.external_endpoint import XiaoZhiEndpointCredentialStore


def main() -> None:
    parser = argparse.ArgumentParser(description="Configure Ren's XiaoZhi MCP endpoint")
    parser.add_argument("--status", action="store_true", help="show configuration status")
    parser.add_argument("--remove", action="store_true", help="remove the stored endpoint")
    args = parser.parse_args()
    store = XiaoZhiEndpointCredentialStore()

    if args.status:
        print("Configured" if store.get() else "Not configured")
        return
    if args.remove:
        print("Removed" if store.delete() else "No stored endpoint was found")
        print("Restart Ren AI to apply the change.")
        return

    print("Paste the complete wss://api.xiaozhi.me/mcp/?token=... endpoint.")
    print("Input is hidden so the token is not left in the terminal history.")
    endpoint = getpass("MCP endpoint: ")
    store.set(endpoint)
    print("Saved securely in Windows Credential Manager.")
    print("Restart Ren AI, then refresh the MCP endpoint in the XiaoZhi Console.")


if __name__ == "__main__":
    main()
