from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

MAX_TEXT_CHARS = 500_000
MAX_BYTES = 2_000_000
DENY_NAMES = {
    "ren.db",
    "integration-secrets.dat",
    "preferences.dat",
    ".runtime.env",
}
DENY_PARTS = {".git", "identities"}


class UserFileService:
    """Path-confined filesystem access for Presence and Operator.

    Every path must resolve inside one of the configured approved roots.
    Ren's own protected state (identities, secrets, memory database) can
    never be read or changed through these tools.
    """

    def __init__(self, roots: list[Path]) -> None:
        self.roots: list[Path] = []
        for root in roots:
            resolved = Path(root).expanduser().resolve()
            if resolved not in self.roots:
                self.roots.append(resolved)

    def status(self) -> dict[str, Any]:
        return {
            "roots": [str(root) for root in self.roots],
            "protected": sorted(DENY_NAMES | DENY_PARTS),
            "read": {"max_bytes": MAX_BYTES, "max_chars": MAX_TEXT_CHARS},
        }

    def _resolve(self, value: str, *, must_exist: bool = False) -> Path:
        raw = str(value or "").strip()
        if not raw:
            raise ValueError("path is required")
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute():
            raise ValueError("path must be absolute")
        resolved = candidate.resolve()
        for root in self.roots:
            try:
                resolved.relative_to(root)
                break
            except ValueError:
                continue
        else:
            raise ValueError(f"path is outside Ren's approved file roots: {resolved}")
        if must_exist and not resolved.exists():
            raise ValueError(f"path does not exist: {resolved}")
        self._deny(resolved)
        return resolved

    @staticmethod
    def _is_denied(path: Path) -> bool:
        parts = {part.casefold() for part in path.parts}
        return bool(parts & DENY_PARTS or path.name.casefold() in DENY_NAMES)

    @classmethod
    def _deny(cls, path: Path) -> None:
        if cls._is_denied(path):
            raise ValueError(f"path is protected: {path}")

    async def list_dir(
        self, path: str, recursive: bool = False, limit: int = 200
    ) -> dict[str, Any]:
        limit = max(1, min(int(limit), 500))
        target = self._resolve(path, must_exist=True)
        if not target.is_dir():
            raise ValueError(f"not a directory: {target}")
        def collect() -> list[dict[str, Any]]:
            entries: list[dict[str, Any]] = []
            try:
                if recursive:
                    children: list[Path] = []
                    for directory, dirnames, filenames in os.walk(
                        target, followlinks=False
                    ):
                        parent = Path(directory)
                        dirnames[:] = [
                            name
                            for name in dirnames
                            if not (parent / name).is_symlink()
                            and not self._is_denied(parent / name)
                        ]
                        children.extend(parent / name for name in filenames)
                else:
                    children = list(target.iterdir())

                for child in children:
                    if child.is_symlink() or self._is_denied(child):
                        continue
                    try:
                        stat = child.stat()
                    except OSError:
                        continue
                    is_file = child.is_file()
                    is_dir = child.is_dir()
                    if is_file or (not recursive and is_dir):
                        entries.append(
                            {
                                "name": child.name,
                                "path": str(child),
                                "type": "dir" if is_dir else "file",
                                "bytes": stat.st_size if is_file else 0,
                                "modified": datetime.fromtimestamp(
                                    stat.st_mtime
                                ).isoformat(timespec="seconds"),
                            }
                        )
            except OSError as exc:
                raise ValueError(f"cannot list path: {exc}") from exc
            entries.sort(key=lambda item: (item["type"], item["name"].casefold()))
            return entries

        entries = await asyncio.to_thread(collect)
        return {"path": str(target), "entries": entries[:limit], "total": len(entries)}

    async def read_text(self, path: str, max_chars: int = 50_000) -> dict[str, Any]:
        max_chars = max(500, min(int(max_chars), MAX_TEXT_CHARS))
        target = self._resolve(path, must_exist=True)
        if not target.is_file():
            raise ValueError(f"not a file: {target}")
        def read() -> tuple[int, bytes]:
            size = target.stat().st_size
            if size > MAX_BYTES:
                raise ValueError(
                    f"file is {size} bytes; the read limit is {MAX_BYTES} bytes"
                )
            try:
                return size, target.read_bytes()
            except OSError as exc:
                raise ValueError(f"cannot read file: {exc}") from exc

        size, data = await asyncio.to_thread(read)
        if b"\x00" in data[:8192]:
            return {
                "path": str(target),
                "bytes": size,
                "binary": True,
                "content": "",
                "truncated": False,
                "note": "Binary file; use tools that understand this format instead of ren.files.read.",
            }
        text = data.decode("utf-8", errors="replace")
        truncated = len(text) > max_chars
        return {
            "path": str(target),
            "bytes": size,
            "binary": False,
            "content": text[:max_chars],
            "truncated": truncated,
        }

    async def write_text(
        self, path: str, content: str, overwrite: bool = True
    ) -> dict[str, Any]:
        text = str(content)
        if len(text.encode("utf-8", errors="replace")) > MAX_BYTES:
            raise ValueError(f"content exceeds the {MAX_BYTES} byte write limit")
        target = self._resolve(path)
        def write() -> dict[str, Any]:
            existed = target.exists()
            if existed and target.is_dir():
                raise ValueError(f"path is a directory: {target}")
            if existed and not overwrite:
                raise ValueError(f"file already exists: {target}")
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    newline="",
                    prefix=f".{target.name}.",
                    suffix=".ren-tmp",
                    dir=target.parent,
                    delete=False,
                ) as handle:
                    handle.write(text)
                    handle.flush()
                    os.fsync(handle.fileno())
                    temporary = Path(handle.name)
                temporary.replace(target)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
            return {
                "path": str(target),
                "bytes": target.stat().st_size,
                "overwritten": existed,
            }

        return await asyncio.to_thread(write)

    async def delete(self, path: str) -> dict[str, Any]:
        target = self._resolve(path, must_exist=True)
        if target in self.roots:
            raise ValueError(f"cannot delete an approved file root: {target}")

        def remove() -> dict[str, Any]:
            removed = {
                "path": str(target),
                "type": "dir" if target.is_dir() else "file",
            }
            try:
                if target.is_dir():
                    shutil.rmtree(target)
                else:
                    target.unlink()
            except OSError as exc:
                raise ValueError(f"cannot delete path: {exc}") from exc
            return removed

        return await asyncio.to_thread(remove)
