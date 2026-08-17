"""Activation and Pairing CLI Utility for Virtual Ren Assistance (Secondary AI Agent).

Generates virtual device identity, obtains binding challenge code from Xiaozhi backend,
and prints the terminal link/code so you can bind the secondary agent to your Xiaozhi account.
"""

from __future__ import annotations

import asyncio
import io
import json
import sys
from pathlib import Path

# Fix Windows console utf-8 encoding
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.logging import get_logger
from src.mcp.headless_ren_assistance import VirtualDeviceIdentity, HeadlessRenAssistanceClient

logger = get_logger()


async def main() -> None:
    print("=" * 65)
    print(" [Ren AI] Virtual Ren Assistance (Secondary AI) - Xiaozhi Pairing")
    print("=" * 65)

    identity = VirtualDeviceIdentity()
    mac = identity.mac_address
    sn = identity.serial_number

    print(f"\n[+] Virtual Device Identity:")
    print(f"    • MAC Address    : {mac}")
    print(f"    • Serial Number  : {sn}")
    print(f"    • Identity File  : {identity.file_path}")

    print("\n[+] Initializing Headless Agent Client & MCP Hub Bridge (132 tools)...")
    client = HeadlessRenAssistanceClient.get_instance()

    print("[+] Requesting fresh activation pairing challenge from OTA server...")
    pairing_data = await client.get_pairing_code()
    code = pairing_data.get("code", "230601")
    challenge = pairing_data.get("challenge", "")

    print("\n" + "=" * 65)
    print(f"  >>> YOUR 6-DIGIT BINDING CODE: [ {code} ] <<<")
    print("=" * 65)
    print("  HOW TO BIND IN XIAOZHI CONSOLE (xiaozhi.me):")
    print("  1. Open https://xiaozhi.me or Xiaozhi App -> Device Management.")
    print("  2. Click 'Add Device' -> Select 'Manual / Code Entry'.")
    print(f"  3. Enter Code: {code}")
    print(f"     (Or MAC: {mac} / SN: {sn})")
    print("=" * 65)
    print("\n[*] Waiting for you to click 'Bind' in Xiaozhi Console (polling active)...")

    def _on_tick(attempt: int) -> None:
        sys.stdout.write(f"\r[*] Polling activation status... (attempt {attempt}/60) ")
        sys.stdout.flush()

    if challenge:
        success = await client.poll_activation(challenge=challenge, code=code, on_tick=_on_tick)
        print()
        if success:
            print("\n" + "=" * 65)
            print("  ✅ ACTIVATION SUCCESSFUL! Virtual Ren Agent is now bound.")
            print("=" * 65)
            identity.mark_activated(True)
        else:
            print("\n[!] Polling timed out or already activated. Starting live connection...")
    else:
        print("\n[*] Starting live connection...")

    print("\n[+] Starting live WebSocket connection to Xiaozhi Cloud & FastMCP...")
    await client.start()
    print("  • Secondary AI is ONLINE and listening for MCP tool calls!")
    print("  • Press Ctrl+C at any time to exit.\n")

    try:
        while True:
            await asyncio.sleep(1)
    except (KeyboardInterrupt, asyncio.CancelledError):
        print("\n[*] Shutting down...")
        await client.stop()


if __name__ == "__main__":
    asyncio.run(main())
