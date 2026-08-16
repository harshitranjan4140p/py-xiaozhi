"""Setup script to pair the Headless Ren Assistance virtual client with Xiaozhi Console."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

# Ensure UTF-8 output on Windows console
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

from src.logging import setup_logging
from src.utils.config_manager import initialize_config


async def main() -> None:
    setup_logging()
    initialize_config()

    from src.mcp.headless_ren_assistance import HeadlessRenAssistanceClient

    print("=" * 60)
    print("🤖 Ren Assistance (Headless Virtual Reasoner Pairing)")
    print("=" * 60)
    client = HeadlessRenAssistanceClient.get_instance()
    print(f"Virtual Device MAC: {client.identity.mac_address}")
    print(f"Virtual Serial No:  {client.identity.serial_number}")
    print("\nRequesting fresh pairing code from Xiaozhi OTA server...")

    try:
        info = await client.get_pairing_code()
        code = info.get("code")
        challenge = info.get("challenge")

        if code and challenge:
            print("\n" + "*" * 60)
            print(f"  👉 YOUR 6-DIGIT PAIRING CODE: {code}")
            print("*" * 60)
            print("\n[LIVE INSTRUCTIONS]")
            print("1. Go to https://console.xiaozhi.me -> Devices (设备列表)")
            print("2. Click 'Add Device' (添加设备) -> Select 'Ren Assistance'")
            print(f"3. Type the 6-digit code: {code}")
            print("4. Click 'Link' (绑定)")
            print("\n--> Actively waiting and polling for you to click Link in the console...")

            def on_tick(attempt: int):
                sys.stdout.write(f"\rWaiting for console approval... (attempt {attempt}/60) ")
                sys.stdout.flush()

            success = await client.poll_activation(challenge, code, on_tick=on_tick)
            print("\n")
            if success:
                print("*" * 60)
                print("  🎉 SUCCESS! Ren Assistance is officially paired & activated!")
                print("*" * 60)
                print("\nYou can now close this window and run runAI.bat.")
            else:
                print("Activation timed out. Please run this script again to get a fresh code.")
        elif info.get("raw") and "websocket" in info["raw"] and not code:
            print("\n" + "*" * 60)
            print("  ✅ Virtual Device is ALREADY paired & authorized on Xiaozhi!")
            print("*" * 60)
        else:
            print(f"Response: {info}")
    except Exception as e:
        print(f"\nError: {e}")
        print("Please check your internet connection.")


if __name__ == "__main__":
    asyncio.run(main())
