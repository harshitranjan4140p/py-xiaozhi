from __future__ import annotations

import uvicorn

from .config import load_settings


def run() -> None:
    settings = load_settings()
    uvicorn.run(
        "ren_core.app:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        log_level="info",
    )


if __name__ == "__main__":
    run()

