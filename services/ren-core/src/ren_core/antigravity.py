from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .config import AntigravitySettings


class AntigravityCliService:
    """Bounded bridge to the Google Antigravity CLI (agy).

    Ren runs agy in headless print mode (``-p``) with JSON output. The CLI
    uses the machine's cached Google OAuth session, so no secrets pass
    through Ren. Auto-approve maps to ``--dangerously-skip-permissions`` and
    is only ever combined with Ren's own boundaries: registered project
    roots, branch-per-cycle git policy, and the audit log.
    """

    def __init__(self, settings: AntigravitySettings) -> None:
        self.settings = settings

    def executable(self) -> str | None:
        if self.settings.executable:
            candidate = Path(self.settings.executable).expanduser()
            if candidate.exists():
                return str(candidate)
        for name in ("agy.exe", "agy"):
            found = shutil.which(name)
            if found:
                return found
        return None

    def _environment(self) -> dict[str, str]:
        environment = os.environ.copy()
        environment["AGY_CLI_DISABLE_AUTO_UPDATE"] = "true"
        return environment

    async def status(self) -> dict[str, Any]:
        executable = self.executable()
        if not executable:
            return {
                "available": False,
                "installed": False,
                "logged_in": False,
                "detail": "Install Antigravity CLI (irm https://antigravity.google/cli/install.ps1 | iex), then run agy once to sign in with your Google account.",
            }
        version = await asyncio.to_thread(self._run_short, [executable, "--version"])
        probe = await asyncio.to_thread(self._probe, executable)
        return {
            "available": bool(probe.get("ok")),
            "installed": version["returncode"] == 0,
            "logged_in": bool(probe.get("ok")),
            "version": version["output"],
            "auth": "google-oauth-cached" if probe.get("ok") else probe.get("detail", "unknown"),
            "executable": executable,
            "policy": {
                "headless": True,
                "auto_approve": self.settings.auto_approve,
                "sandbox": self.settings.sandbox,
                "print_timeout_seconds": self.settings.print_timeout_seconds,
            },
            "sign_in_action": (
                ""
                if probe.get("ok")
                else "Run `agy` once and complete the Google sign-in in the browser."
            ),
        }

    def _run_short(self, command: list[str]) -> dict[str, Any]:
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                env=self._environment(),
                timeout=90,
            )
            return {
                "returncode": result.returncode,
                "output": (result.stdout or result.stderr or "").strip(),
            }
        except Exception as exc:
            return {"returncode": -1, "output": str(exc)}

    def _probe(self, executable: str) -> dict[str, Any]:
        try:
            result = subprocess.run(
                [
                    executable,
                    "-p",
                    "reply with the single word pong",
                    "--output-format",
                    "json",
                    "--print-timeout",
                    "30s",
                ],
                capture_output=True,
                text=True,
                env=self._environment(),
                timeout=60,
            )
            data: dict[str, Any] = {}
            if result.stdout.strip().startswith("{"):
                try:
                    data = json.loads(result.stdout)
                except json.JSONDecodeError:
                    data = {}
            combined = f"{result.stdout}\n{result.stderr}".casefold()
            if "authentication required" in combined:
                return {"ok": False, "detail": "not signed in"}
            return {
                "ok": result.returncode == 0 and data.get("status") == "SUCCESS",
                "detail": "signed in" if result.returncode == 0 else str(result.stderr or result.stdout).strip()[:200],
            }
        except Exception as exc:
            return {"ok": False, "detail": str(exc)[:200]}

    async def run(
        self,
        prompt: str,
        cwd: Path,
        *,
        timeout_seconds: int | None = None,
        max_output_chars: int = 20_000,
    ) -> dict[str, Any]:
        executable = self.executable()
        if not executable:
            return {"ok": False, "error": "Antigravity CLI is not installed"}
        timeout = timeout_seconds or self.settings.print_timeout_seconds
        command = [
            executable,
            "-p",
            prompt,
            "--output-format",
            "json",
            "--print-timeout",
            f"{timeout}s",
        ]
        if self.settings.model:
            command += ["--model", self.settings.model]
        if self.settings.effort:
            command += ["--effort", self.settings.effort]
        if self.settings.auto_approve:
            command.append("--dangerously-skip-permissions")
        if self.settings.sandbox:
            command.append("--sandbox")

        def invoke() -> dict[str, Any]:
            try:
                result = subprocess.run(
                    command,
                    cwd=str(cwd),
                    capture_output=True,
                    text=True,
                    env=self._environment(),
                    timeout=timeout + 120,
                )
            except subprocess.TimeoutExpired:
                return {"ok": False, "error": "agy run timed out", "timed_out": True}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
            data: dict[str, Any] = {}
            if result.stdout.strip().startswith("{"):
                try:
                    data = json.loads(result.stdout)
                except json.JSONDecodeError:
                    data = {"raw_output": result.stdout[:2000]}
            combined = f"{result.stdout}\n{result.stderr}".casefold()
            if "authentication required" in combined:
                return {
                    "ok": False,
                    "error": "agy is not signed in; run `agy` once and complete Google sign-in",
                }
            response = str(data.get("response") or "")
            truncated = len(response) > max_output_chars
            return {
                "ok": result.returncode == 0 and data.get("status") == "SUCCESS",
                "status": data.get("status", "ERROR" if result.returncode else "UNKNOWN"),
                "response": response[:max_output_chars],
                "truncated": truncated,
                "conversation_id": str(data.get("conversation_id") or ""),
                "duration_seconds": data.get("duration_seconds"),
                "num_turns": data.get("num_turns"),
                "usage": data.get("usage") or {},
                "error": (
                    str(result.stderr or "").strip()[:2000]
                    if result.returncode != 0
                    else ""
                ),
            }

        return await asyncio.to_thread(invoke)
