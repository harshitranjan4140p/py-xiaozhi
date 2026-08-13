"""Bounded, read-only Codex CLI runs for voice-requested project inspection."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
from typing import Any

from src.utils.resource_finder import get_app_root


class CodexCliService:
    """Ask Codex about the Ren workspace without granting write access."""

    def __init__(self, timeout_seconds: float = 120.0) -> None:
        self._timeout_seconds = timeout_seconds

    async def inspect_project(self, args: dict[str, Any]) -> str:
        request = str(args.get("request") or "").strip()
        if not request:
            raise ValueError("A project question or inspection request is required")
        if len(request) > 1500:
            raise ValueError("Codex request is too long")

        executable = shutil.which("codex.cmd" if os.name == "nt" else "codex")
        if not executable:
            raise RuntimeError("The official Codex CLI is not installed")

        workspace = get_app_root()
        command = [
            executable,
            "exec",
            "--sandbox",
            "read-only",
            "--ephemeral",
            "--ignore-user-config",
            "--color",
            "never",
            "-C",
            str(workspace),
            "-",
        ]
        process = await asyncio.create_subprocess_exec(
            *command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        prompt = (
            "You are being called by Ren AI for a strictly read-only inspection. "
            "Do not edit, create, delete, move, or execute project files. Give a concise, "
            "plain-English answer suitable for speech. Request:\n" + request
        )
        try:
            stdout, _stderr = await asyncio.wait_for(
                process.communicate(prompt.encode("utf-8")),
                timeout=self._timeout_seconds,
            )
        except asyncio.TimeoutError as exc:
            process.kill()
            await process.wait()
            raise TimeoutError("Codex inspection timed out") from exc

        output = stdout.decode("utf-8", errors="replace").strip()
        if process.returncode != 0:
            # Never return raw stderr; it can contain local paths or provider details.
            raise RuntimeError(f"Codex inspection failed with exit code {process.returncode}")
        if not output:
            raise RuntimeError("Codex returned no answer")
        return json.dumps(
            {
                "mode": "read-only",
                "workspace": workspace.name,
                "answer": output[-12_000:],
            },
            ensure_ascii=False,
        )
