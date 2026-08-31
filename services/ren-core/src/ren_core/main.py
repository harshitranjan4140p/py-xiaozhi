from __future__ import annotations

import os
import tempfile

import uvicorn

from .config import load_settings


def _configure_environment(settings) -> None:
    """Keep all temp-file activity on the data drive.

    The system %TEMP% folder may live on a nearly full system drive. Pointing
    Python's tempfile module and the TMP/TEMP environment of every child
    process (Codex CLI, Playwright, Docker CLI, git) at a folder inside Ren's
    own data directory keeps runtime scratch off the system drive.
    """
    scratch = settings.data_dir / "tmp"
    scratch.mkdir(parents=True, exist_ok=True)
    tempfile.tempdir = str(scratch)
    os.environ["TMP"] = str(scratch)
    os.environ["TEMP"] = str(scratch)


def run() -> None:
    settings = load_settings()
    _configure_environment(settings)
    uvicorn.run(
        "ren_core.app:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        log_level="info",
        ws_ping_interval=20,
        ws_ping_timeout=90,
    )


if __name__ == "__main__":
    run()

