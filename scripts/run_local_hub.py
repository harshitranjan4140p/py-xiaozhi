"""Script to launch the standalone Local PC Central MCP Hub."""

import asyncio
from src.mcp.local_hub import main

if __name__ == "__main__":
    asyncio.run(main())
