"""Everything Search Engine Integration for Ultra-Fast Windows File Searching."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from src.logging import get_logger

logger = get_logger()


class EverythingSearchEngine:
    """Wrapper for Voidtools Everything command line utility (es.exe) and native fallbacks."""

    def __init__(self, es_path: str | None = None) -> None:
        self.es_path = es_path or self._find_es_executable()

    @staticmethod
    def _find_es_executable() -> str | None:
        """Locate es.exe in PATH or standard installation directories."""
        found = shutil.which("es") or shutil.which("es.exe")
        if found:
            return found

        standard_locations = [
            r"C:\Program Files\Everything\es.exe",
            r"C:\Program Files (x86)\Everything\es.exe",
            r"C:\Tools\Everything\es.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Everything\es.exe"),
        ]
        for loc in standard_locations:
            if os.path.isfile(loc):
                return loc
        return None

    def is_available(self) -> bool:
        """Check if Everything CLI is available and functional."""
        if not self.es_path:
            return False
        try:
            res = subprocess.run(
                [self.es_path, "-get-result-count", "1"],
                capture_output=True,
                text=True,
                timeout=2,
            )
            return res.returncode == 0
        except Exception:
            return False

    def search(
        self,
        query: str,
        *,
        max_results: int = 30,
        sort: str = "date-modified-desc",
        case_sensitive: bool = False,
        extension: str | None = None,
    ) -> list[dict[str, Any]]:
        """Run ultra-fast file search query."""
        if not query.strip():
            return []

        if self.es_path:
            try:
                cmd = [
                    self.es_path,
                    "-n",
                    str(max_results),
                    "-size",
                    "-date-modified",
                ]
                if case_sensitive:
                    cmd.append("-case")
                if extension:
                    cmd.extend(["-ext", extension.lstrip(".")])

                if sort == "date-modified-desc":
                    cmd.extend(["-sort", "date-modified-descending"])
                elif sort == "size-desc":
                    cmd.extend(["-sort", "size-descending"])

                cmd.append(query)

                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=5,
                    encoding="utf-8",
                    errors="replace",
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    results = []
                    for line in proc.stdout.strip().splitlines():
                        line = line.strip()
                        if not line:
                            continue
                        path_obj = Path(line.split("\t")[0] if "\t" in line else line)
                        try:
                            exists = path_obj.exists()
                            is_dir = path_obj.is_dir() if exists else False
                            size = path_obj.stat().st_size if (exists and not is_dir) else 0
                            modified = (
                                path_obj.stat().st_mtime if exists else 0
                            )
                        except Exception:
                            exists = False
                            is_dir = False
                            size = 0
                            modified = 0

                        results.append(
                            {
                                "path": str(path_obj),
                                "name": path_obj.name,
                                "is_directory": is_dir,
                                "size_bytes": size,
                                "modified_timestamp": modified,
                                "source": "everything_index",
                            }
                        )
                    if results:
                        return results[:max_results]
            except Exception as e:
                logger.warning("Everything CLI search failed, using fallback: %s", e)

        # Native Windows fallback
        return self._fallback_search(query, max_results=max_results)

    def _fallback_search(self, query: str, max_results: int = 30) -> list[dict[str, Any]]:
        """Fallback search across user home and common roots if Everything service is offline."""
        import fnmatch

        results: list[dict[str, Any]] = []
        roots = [Path.home()]
        app_drive = Path.cwd().anchor
        if app_drive and Path(app_drive).exists() and Path(app_drive) not in roots:
            roots.append(Path(app_drive))

        pattern = f"*{query}*" if "*" not in query else query
        for root in roots:
            try:
                for dirpath, dirnames, filenames in os.walk(str(root)):
                    # Skip system / hidden directories
                    dirnames[:] = [
                        d
                        for d in dirnames
                        if not d.startswith(".")
                        and d.lower()
                        not in {"node_modules", "$recycle.bin", "appdata", "windows"}
                    ]
                    for fname in filenames:
                        if fnmatch.fnmatch(fname.lower(), pattern.lower()):
                            full_path = Path(dirpath) / fname
                            try:
                                stat = full_path.stat()
                                results.append(
                                    {
                                        "path": str(full_path),
                                        "name": fname,
                                        "is_directory": False,
                                        "size_bytes": stat.st_size,
                                        "modified_timestamp": stat.st_mtime,
                                        "source": "filesystem_walk",
                                    }
                                )
                            except Exception:
                                pass
                            if len(results) >= max_results:
                                return results
            except Exception:
                continue

        return results
