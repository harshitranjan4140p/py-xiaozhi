from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class WorkspaceService:
    """A path-confined artifact workspace plus optional Docker execution."""

    MAX_TEXT_CHARS = 500_000
    MAX_READ_BYTES = 2_000_000

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    async def status(self) -> dict[str, Any]:
        def inspect() -> tuple[int, int]:
            count = 0
            total = 0
            for path in self.root.rglob("*"):
                if path.is_file() and not path.is_symlink():
                    count += 1
                    try:
                        total += path.stat().st_size
                    except OSError:
                        pass
            return count, total

        count, total = await asyncio.to_thread(inspect)
        return {
            "ok": True,
            "root": str(self.root),
            "files": count,
            "bytes": total,
            "scope": "Ren-managed artifacts only",
        }

    async def list_files(
        self, relative: str = "", *, recursive: bool = False, limit: int = 200
    ) -> dict[str, Any]:
        directory = self._resolve(relative)
        if not directory.exists():
            raise FileNotFoundError(f"Workspace path does not exist: {relative}")
        if not directory.is_dir():
            raise NotADirectoryError(f"Workspace path is not a directory: {relative}")

        def inspect() -> list[dict[str, Any]]:
            iterator = directory.rglob("*") if recursive else directory.iterdir()
            entries: list[dict[str, Any]] = []
            for path in iterator:
                if path.is_symlink():
                    continue
                try:
                    stat = path.stat()
                except OSError:
                    continue
                entries.append(
                    {
                        "path": path.relative_to(self.root).as_posix(),
                        "type": "directory" if path.is_dir() else "file",
                        "bytes": stat.st_size if path.is_file() else None,
                        "modified_at": datetime.fromtimestamp(
                            stat.st_mtime, UTC
                        ).isoformat(),
                    }
                )
                if len(entries) >= max(1, min(limit, 500)):
                    break
            return entries

        entries = await asyncio.to_thread(inspect)
        return {"ok": True, "path": relative, "entries": entries}

    async def read_text(self, relative: str, max_chars: int = 50_000) -> dict[str, Any]:
        path = self._resolve(relative)
        if not path.is_file():
            raise FileNotFoundError(f"Workspace file does not exist: {relative}")
        size = path.stat().st_size
        if size > self.MAX_READ_BYTES:
            raise ValueError("Workspace file is too large for one read")
        text = await asyncio.to_thread(path.read_text, encoding="utf-8", errors="replace")
        limit = max(500, min(max_chars, self.MAX_TEXT_CHARS))
        return {
            "ok": True,
            "path": path.relative_to(self.root).as_posix(),
            "text": text[:limit],
            "bytes": size,
            "truncated": len(text) > limit,
        }

    async def write_text(
        self, relative: str, content: str, *, overwrite: bool = True
    ) -> dict[str, Any]:
        if len(content) > self.MAX_TEXT_CHARS:
            raise ValueError("Workspace content is too large for one write")
        path = self._resolve(relative)
        if path == self.root:
            raise ValueError("A workspace filename is required")
        if path.exists() and path.is_dir():
            raise IsADirectoryError(f"Workspace path is a directory: {relative}")
        if path.exists() and not overwrite:
            raise FileExistsError(f"Workspace file already exists: {relative}")

        def atomic_write() -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="",
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".ren-tmp",
                delete=False,
            ) as handle:
                temporary = Path(handle.name)
                handle.write(content)
            try:
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)

        await asyncio.to_thread(atomic_write)
        return {
            "ok": True,
            "path": path.relative_to(self.root).as_posix(),
            "absolute_path": str(path),
            "bytes": path.stat().st_size,
        }

    async def search(
        self, query: str, relative: str = "", *, pattern: str = "*", limit: int = 50
    ) -> dict[str, Any]:
        needle = query.strip().casefold()
        if not needle or len(needle) > 300:
            raise ValueError("Workspace search query must be between 1 and 300 characters")
        directory = self._resolve(relative)
        if not directory.is_dir():
            raise NotADirectoryError(f"Workspace path is not a directory: {relative}")

        def find() -> list[dict[str, Any]]:
            matches: list[dict[str, Any]] = []
            for path in directory.rglob(pattern or "*"):
                if not path.is_file() or path.is_symlink():
                    continue
                relative_path = path.relative_to(self.root).as_posix()
                if needle in relative_path.casefold():
                    matches.append({"path": relative_path, "match": "filename"})
                elif path.stat().st_size <= self.MAX_READ_BYTES:
                    try:
                        for number, line in enumerate(
                            path.read_text(encoding="utf-8", errors="replace").splitlines(), 1
                        ):
                            if needle in line.casefold():
                                matches.append(
                                    {
                                        "path": relative_path,
                                        "match": "content",
                                        "line": number,
                                        "preview": line.strip()[:500],
                                    }
                                )
                                break
                    except OSError:
                        pass
                if len(matches) >= max(1, min(limit, 100)):
                    break
            return matches

        matches = await asyncio.to_thread(find)
        return {"ok": True, "query": query, "matches": matches}

    def present_path(self, relative: str) -> Path:
        path = self._resolve(relative)
        if not path.is_file():
            raise FileNotFoundError(f"Workspace artifact does not exist: {relative}")
        return path

    async def sandbox_status(self) -> dict[str, Any]:
        docker = shutil.which("docker")
        if not docker:
            return {
                "ok": True,
                "available": False,
                "engine": "docker",
                "reason": "Docker CLI is not installed",
                "workspace": str(self.root),
            }

        def check() -> tuple[bool, str]:
            try:
                result = subprocess.run(
                    [docker, "version", "--format", "{{.Server.Version}}"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                detail = (result.stdout or result.stderr).strip()
                return result.returncode == 0, detail
            except (OSError, subprocess.TimeoutExpired) as exc:
                return False, str(exc)

        available, detail = await asyncio.to_thread(check)
        reason = "" if available else (
            detail or "Docker CLI is installed, but the Docker Desktop engine is not running"
        )
        return {
            "ok": True,
            "available": available,
            "engine": "docker",
            "detail": detail,
            "reason": reason,
            "workspace": str(self.root),
            "boundary": "container with only the Ren workspace mounted",
        }

    async def run_sandboxed(
        self,
        runtime: str,
        script: str,
        *,
        timeout_seconds: int = 60,
        network: bool = False,
    ) -> dict[str, Any]:
        if not script.strip() or len(script) > 100_000:
            raise ValueError("Sandbox script must be between 1 and 100000 characters")
        status = await self.sandbox_status()
        if not status["available"]:
            raise RuntimeError(
                "The OS sandbox is unavailable because Docker Desktop is not running. "
                "Ren will not pretend that an unrestricted host process is isolated."
            )
        selected = runtime.strip().lower()
        images = {"python": "python:3.12-slim", "node": "node:22-alpine"}
        if selected not in images:
            raise ValueError("Sandbox runtime must be python or node")
        interpreter = "python" if selected == "python" else "node"
        command = [
            shutil.which("docker") or "docker",
            "run",
            "--rm",
            "--network",
            "bridge" if network else "none",
            "--memory",
            "512m",
            "--cpus",
            "1",
            "--pids-limit",
            "128",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=128m",
            "--mount",
            f"type=bind,source={self.root},target=/workspace",
            "--workdir",
            "/workspace",
            images[selected],
            interpreter,
            "-c",
            script,
        ]

        def execute() -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=max(1, min(timeout_seconds, 300)),
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )

        try:
            result = await asyncio.to_thread(execute)
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError("Sandbox execution exceeded its time limit") from exc
        return {
            "ok": result.returncode == 0,
            "runtime": selected,
            "exit_code": result.returncode,
            "stdout": result.stdout[-30_000:],
            "stderr": result.stderr[-30_000:],
            "network": network,
        }

    def _resolve(self, relative: str) -> Path:
        value = relative.strip().replace("\\", "/")
        if "\x00" in value or ":" in value or Path(value).is_absolute():
            raise ValueError("Workspace paths must be relative")
        candidate = (self.root / value).resolve(strict=False)
        try:
            candidate.relative_to(self.root)
        except ValueError as exc:
            raise ValueError("Workspace path escapes Ren's managed directory") from exc
        return candidate
