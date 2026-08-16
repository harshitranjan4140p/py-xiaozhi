"""Bounded, read-only Windows PC, process, screen, and file inspection."""

from __future__ import annotations

import fnmatch
import json
import os
import platform
import shutil
import subprocess
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psutil

from .everything_search import EverythingSearchEngine

_TEXT_EXTENSIONS = {
    ".bat",
    ".cfg",
    ".conf",
    ".cs",
    ".css",
    ".csv",
    ".html",
    ".ini",
    ".java",
    ".js",
    ".json",
    ".jsx",
    ".log",
    ".md",
    ".ps1",
    ".py",
    ".rs",
    ".sql",
    ".toml",
    ".ts",
    ".tsx",
    ".txt",
    ".xml",
    ".yaml",
    ".yml",
}

_BLOCKED_DIRECTORIES = {
    "$recycle.bin",
    ".aws",
    ".azure",
    ".codex",
    ".git",
    ".gnupg",
    ".ssh",
    ".venv",
    "appdata",
    "credentials",
    "node_modules",
    "system volume information",
}

_SENSITIVE_NAME_PARTS = {
    "app_password",
    "credential",
    "id_rsa",
    "login data",
    "oauth",
    "password",
    "secret",
    "token",
}


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


class PCService:
    """Provides read-only information while blocking common secret locations."""

    def __init__(self, roots: list[str] | None = None) -> None:
        candidates = roots or self._default_roots()
        self._roots: list[Path] = []
        for value in candidates:
            try:
                root = Path(os.path.expandvars(value)).expanduser().resolve()
            except OSError:
                continue
            if root.exists() and root not in self._roots:
                self._roots.append(root)

    @staticmethod
    def _default_roots() -> list[str]:
        values = [str(Path.home())]
        app_drive = Path.cwd().anchor
        if app_drive:
            values.append(app_drive)
        return values

    @property
    def roots(self) -> list[str]:
        return [str(root) for root in self._roots]

    def _resolve(self, value: str) -> Path:
        if not value.strip():
            raise ValueError("A path is required")
        return Path(os.path.expandvars(value)).expanduser().resolve()

    def _is_allowed(self, path: Path) -> bool:
        for root in self._roots:
            if path == root or root in path.parents:
                return True
        return False

    def _is_blocked(self, path: Path) -> bool:
        policy_parts = path.parts
        for root in self._roots:
            if path == root or root in path.parents:
                policy_parts = path.relative_to(root).parts
                break
        lowered_parts = [part.casefold() for part in policy_parts]
        if any(part in _BLOCKED_DIRECTORIES for part in lowered_parts):
            return True

        name = path.name.casefold()
        if name.startswith(".env"):
            return True
        if any(marker in name for marker in _SENSITIVE_NAME_PARTS):
            return True

        normalized = str(path).replace("/", "\\").casefold()
        return "py-xiaozhi\\py-xiaozhi\\config\\" in normalized

    def _checked_path(self, value: str) -> Path:
        path = self._resolve(value)
        if not self._is_allowed(path):
            raise PermissionError("Path is outside Ren AI's allowed read-only roots")
        if self._is_blocked(path):
            raise PermissionError("Path is blocked because it may contain credentials or private application data")
        return path

    def allowed_roots_payload(self, _args: dict[str, Any]) -> str:
        return _json(
            {
                "mode": "read-only",
                "allowed_roots": self.roots,
                "protections": [
                    "No file creation, editing, deletion, moving, or execution",
                    "Credential stores, .env files, browser/app data, and secret-named files are blocked",
                    "File contents are bounded before being returned to the remote model",
                ],
            }
        )

    def list_directory_payload(self, args: dict[str, Any]) -> str:
        path = self._checked_path(args["path"])
        limit = max(1, min(int(args.get("limit", 50)), 100))
        if not path.exists() or not path.is_dir():
            raise FileNotFoundError("Directory was not found")

        items: list[dict[str, Any]] = []
        for child in sorted(path.iterdir(), key=lambda item: (not item.is_dir(), item.name.casefold())):
            if self._is_blocked(child):
                continue
            try:
                stat = child.stat()
            except OSError:
                continue
            items.append(
                {
                    "name": child.name,
                    "path": str(child),
                    "type": "directory" if child.is_dir() else "file",
                    "size_bytes": None if child.is_dir() else stat.st_size,
                    "modified": datetime.fromtimestamp(stat.st_mtime).astimezone().isoformat(),
                }
            )
            if len(items) >= limit:
                break
        return _json({"path": str(path), "items": items, "limit": limit})

    def search_files_payload(self, args: dict[str, Any]) -> str:
        query = (args.get("query") or "").strip()
        if not query:
            raise ValueError("A file name or wildcard query is required")
        limit = max(1, min(int(args.get("limit", 20)), 50))
        requested_root = (args.get("root") or "").strip()
        search_roots = [self._checked_path(requested_root)] if requested_root else self._roots
        wildcard = any(char in query for char in "*?[]")
        query_folded = query.casefold()
        results: list[dict[str, Any]] = []
        scanned = 0
        deadline = time.monotonic() + 5.0

        for root in search_roots:
            if not root.exists() or not root.is_dir() or self._is_blocked(root):
                continue
            for current, dirnames, filenames in os.walk(root):
                current_path = Path(current)
                dirnames[:] = [
                    name for name in dirnames if not self._is_blocked(current_path / name)
                ]
                for filename in filenames:
                    scanned += 1
                    if scanned > 100_000 or time.monotonic() > deadline:
                        return _json(
                            {
                                "query": query,
                                "results": results,
                                "partial": True,
                                "reason": "bounded search limit reached",
                            }
                        )
                    matches = (
                        fnmatch.fnmatch(filename.casefold(), query_folded)
                        if wildcard
                        else query_folded in filename.casefold()
                    )
                    if not matches:
                        continue
                    path = current_path / filename
                    if self._is_blocked(path):
                        continue
                    try:
                        stat = path.stat()
                    except OSError:
                        continue
                    results.append(
                        {
                            "name": filename,
                            "path": str(path),
                            "size_bytes": stat.st_size,
                            "modified": datetime.fromtimestamp(stat.st_mtime).astimezone().isoformat(),
                        }
                    )
                    if len(results) >= limit:
                        return _json({"query": query, "results": results, "partial": False})
        return _json({"query": query, "results": results, "partial": False})

    def read_text_payload(self, args: dict[str, Any]) -> str:
        path = self._checked_path(args["path"])
        max_chars = max(500, min(int(args.get("max_chars", 10_000)), 24_000))
        if not path.exists() or not path.is_file():
            raise FileNotFoundError("File was not found")
        if path.suffix.casefold() not in _TEXT_EXTENSIONS:
            raise ValueError("Only plain-text, code, configuration, CSV, and log files are readable in this first version")
        if path.stat().st_size > 2 * 1024 * 1024:
            raise ValueError("File exceeds the 2 MB safety limit")

        raw = path.read_bytes()[: max_chars * 4 + 4]
        if b"\x00" in raw[:4096]:
            raise ValueError("File appears to be binary")
        text = raw.decode("utf-8-sig", errors="replace")
        truncated = len(text) > max_chars or path.stat().st_size > len(raw)
        return _json(
            {
                "path": str(path),
                "content": text[:max_chars],
                "truncated": truncated,
                "mode": "read-only",
            }
        )

    @staticmethod
    def _number(value: str, integer: bool = False) -> int | float | None:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return int(number) if integer else round(number, 2)

    @staticmethod
    def _gpu_snapshot() -> list[dict[str, Any]]:
        executable = shutil.which("nvidia-smi")
        if not executable:
            return []
        command = [
            executable,
            "--query-gpu=index,name,driver_version,temperature.gpu,utilization.gpu,utilization.memory,memory.used,memory.total,power.draw",
            "--format=csv,noheader,nounits",
        ]
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=5,
                check=True,
                creationflags=flags,
            )
        except (OSError, subprocess.SubprocessError):
            return []

        result: list[dict[str, Any]] = []
        for line in completed.stdout.splitlines():
            fields = [field.strip() for field in line.split(",")]
            if len(fields) != 9:
                continue
            result.append(
                {
                    "index": PCService._number(fields[0], integer=True),
                    "name": fields[1],
                    "driver": fields[2],
                    "temperature_c": PCService._number(fields[3]),
                    "gpu_usage_percent": PCService._number(fields[4]),
                    "memory_controller_usage_percent": PCService._number(fields[5]),
                    "memory_used_mb": PCService._number(fields[6], integer=True),
                    "memory_total_mb": PCService._number(fields[7], integer=True),
                    "power_watts": PCService._number(fields[8]),
                }
            )
        return result

    @staticmethod
    def _hardware_monitor_temperatures() -> list[dict[str, Any]]:
        if os.name != "nt":
            return []
        try:
            import pythoncom
            import win32com.client
        except ImportError:
            return []

        pythoncom.CoInitialize()
        try:
            locator = win32com.client.Dispatch("WbemScripting.SWbemLocator")
            for namespace, source in (
                (r"root\LibreHardwareMonitor", "LibreHardwareMonitor"),
                (r"root\OpenHardwareMonitor", "OpenHardwareMonitor"),
            ):
                try:
                    service = locator.ConnectServer(".", namespace)
                    sensors = service.ExecQuery(
                        "SELECT Name, Value, Parent FROM Sensor WHERE SensorType='Temperature'"
                    )
                    values = [
                        {
                            "name": str(sensor.Name),
                            "temperature_c": round(float(sensor.Value), 1),
                            "parent": str(sensor.Parent),
                            "source": source,
                        }
                        for sensor in sensors
                    ]
                    if values:
                        del sensors, service, locator
                        return values
                except Exception:
                    continue
        finally:
            pythoncom.CoUninitialize()
        return []

    @staticmethod
    def _windows_thermal_zones() -> list[dict[str, Any]]:
        if os.name != "nt":
            return []
        try:
            import pythoncom
            import win32com.client
        except ImportError:
            return []

        pythoncom.CoInitialize()
        try:
            locator = win32com.client.Dispatch("WbemScripting.SWbemLocator")
            service = locator.ConnectServer(".", r"root\cimv2")
            query = "SELECT Name, HighPrecisionTemperature FROM Win32_PerfFormattedData_Counters_ThermalZoneInformation"
            values = []
            for sensor in service.ExecQuery(query):
                raw = float(sensor.HighPrecisionTemperature)
                values.append(
                    {
                        "name": str(sensor.Name),
                        "temperature_c": round(raw / 10.0 - 273.15, 1),
                        "source": "Windows ACPI thermal zone (not guaranteed to be CPU package temperature)",
                    }
                )
            del service, locator
            return values
        except Exception:
            return []
        finally:
            pythoncom.CoUninitialize()

    def temperatures_payload(self, _args: dict[str, Any]) -> str:
        monitor_values = self._hardware_monitor_temperatures()
        return _json(
            {
                "gpu": self._gpu_snapshot(),
                "hardware_monitor_sensors": monitor_values,
                "windows_thermal_zones": [] if monitor_values else self._windows_thermal_zones(),
                "cpu_temperature_note": (
                    "Exact CPU package/core temperatures are available when LibreHardwareMonitor or OpenHardwareMonitor is running. "
                    "Windows ACPI thermal zones are shown only as a fallback and may represent the motherboard or chassis."
                ),
            }
        )

    def overview_payload(self, _args: dict[str, Any]) -> str:
        cpu = psutil.cpu_percent(interval=0.2)
        memory = psutil.virtual_memory()
        boot = datetime.fromtimestamp(psutil.boot_time(), tz=timezone.utc).astimezone()
        disks: list[dict[str, Any]] = []
        for partition in psutil.disk_partitions(all=False):
            try:
                usage = psutil.disk_usage(partition.mountpoint)
            except (OSError, PermissionError):
                continue
            disks.append(
                {
                    "drive": partition.mountpoint,
                    "used_gb": round(usage.used / 1024**3, 1),
                    "total_gb": round(usage.total / 1024**3, 1),
                    "usage_percent": usage.percent,
                }
            )
        network = psutil.net_io_counters()
        return _json(
            {
                "observed_at": datetime.now().astimezone().isoformat(),
                "computer": platform.node(),
                "operating_system": platform.platform(),
                "uptime_since": boot.isoformat(),
                "cpu": {
                    "usage_percent": cpu,
                    "physical_cores": psutil.cpu_count(logical=False),
                    "logical_cores": psutil.cpu_count(logical=True),
                    "frequency_mhz": round(psutil.cpu_freq().current, 0) if psutil.cpu_freq() else None,
                },
                "memory": {
                    "usage_percent": memory.percent,
                    "used_gb": round(memory.used / 1024**3, 1),
                    "available_gb": round(memory.available / 1024**3, 1),
                    "total_gb": round(memory.total / 1024**3, 1),
                },
                "disks": disks,
                "gpu": self._gpu_snapshot(),
                "network_totals": {
                    "sent_gb": round(network.bytes_sent / 1024**3, 2),
                    "received_gb": round(network.bytes_recv / 1024**3, 2),
                },
            }
        )

    @staticmethod
    def top_processes_payload(args: dict[str, Any]) -> str:
        sort_by = (args.get("sort_by") or "cpu").casefold()
        if sort_by not in {"cpu", "memory"}:
            raise ValueError("sort_by must be 'cpu' or 'memory'")
        limit = max(1, min(int(args.get("limit", 10)), 25))
        processes: list[psutil.Process] = []
        for process in psutil.process_iter(["pid", "name"]):
            try:
                process.cpu_percent(None)
                processes.append(process)
            except (psutil.AccessDenied, psutil.NoSuchProcess):
                continue
        time.sleep(0.25)

        rows: list[dict[str, Any]] = []
        for process in processes:
            try:
                memory = process.memory_info().rss
                rows.append(
                    {
                        "pid": process.pid,
                        "name": process.name(),
                        "cpu_percent": round(process.cpu_percent(None), 1),
                        "memory_mb": round(memory / 1024**2, 1),
                        "status": process.status(),
                    }
                )
            except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess):
                continue
        key = "cpu_percent" if sort_by == "cpu" else "memory_mb"
        rows.sort(key=lambda row: row[key], reverse=True)
        return _json({"sort_by": sort_by, "processes": rows[:limit]})

    @staticmethod
    def screen_context_payload(args: dict[str, Any]) -> str:
        limit = max(1, min(int(args.get("limit", 20)), 40))
        if os.name != "nt":
            return _json({"error": "Detailed screen context is currently implemented for Windows"})
        try:
            import win32gui
            import win32process
        except ImportError as exc:
            raise RuntimeError("Windows screen APIs are unavailable") from exc

        foreground = win32gui.GetForegroundWindow()
        windows: list[dict[str, Any]] = []

        def collect(hwnd: int, _extra: int) -> bool:
            if not win32gui.IsWindowVisible(hwnd):
                return True
            title = win32gui.GetWindowText(hwnd).strip()
            if not title:
                return True
            try:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                process_name = psutil.Process(pid).name()
            except (psutil.AccessDenied, psutil.NoSuchProcess, OSError):
                pid = 0
                process_name = "unknown"
            windows.append(
                {
                    "foreground": hwnd == foreground,
                    "title": title[:300],
                    "process": process_name,
                    "pid": pid,
                }
            )
            return len(windows) < limit

        win32gui.EnumWindows(collect, 0)
        windows.sort(key=lambda row: not row["foreground"])
        return _json(
            {
                "visible_windows": windows[:limit],
                "visual_screen_tool": "take_screenshot",
                "privacy_note": "The visual tool captures the desktop only when explicitly requested and sends the image to XiaoZhi's vision endpoint for analysis.",
            }
        )

    def everything_search_payload(self, args: dict[str, Any]) -> str:
        query = (args.get("query") or "").strip()
        if not query:
            raise ValueError("Query string is required for Everything search")
        limit = max(1, min(int(args.get("limit", 30)), 100))
        ext = (args.get("extension") or "").strip() or None
        engine = EverythingSearchEngine()
        results = engine.search(query, max_results=limit, extension=ext)
        return _json(
            {
                "query": query,
                "total_found": len(results),
                "results": results,
                "engine_used": "everything_cli" if engine.is_available() else "filesystem_walk",
            }
        )

    def write_text_payload(self, args: dict[str, Any]) -> str:
        path_str = (args.get("path") or "").strip()
        content = args.get("content", "")
        confirmed = bool(args.get("confirmed", False))
        if not path_str:
            raise ValueError("Target path is required")

        path = self._checked_path(path_str)
        if not confirmed:
            action_desc = "create and write to" if not path.exists() else "overwrite"
            return _json(
                {
                    "status": "confirmation_required",
                    "action": "write",
                    "path": str(path),
                    "message": (
                        f"I need your explicit verbal confirmation to {action_desc} the file "
                        f"'{path.name}'. Please ask the user for confirmation and call this tool "
                        "with confirmed=true only after they verbally say yes."
                    ),
                }
            )

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return _json(
            {
                "status": "success",
                "action": "write",
                "path": str(path),
                "bytes_written": len(content.encode("utf-8")),
            }
        )

    def edit_text_payload(self, args: dict[str, Any]) -> str:
        path_str = (args.get("path") or "").strip()
        old_text = args.get("old_text", "")
        new_text = args.get("new_text", "")
        confirmed = bool(args.get("confirmed", False))
        if not path_str:
            raise ValueError("Target path is required")

        path = self._checked_path(path_str)
        if not path.exists() or not path.is_file():
            raise FileNotFoundError(f"File '{path_str}' not found")

        if not confirmed:
            return _json(
                {
                    "status": "confirmation_required",
                    "action": "edit",
                    "path": str(path),
                    "message": (
                        f"I need your explicit verbal confirmation to modify the file '{path.name}'. "
                        "Please ask the user for confirmation and call this tool with confirmed=true "
                        "only after they verbally agree."
                    ),
                }
            )

        content = path.read_text(encoding="utf-8")
        if old_text not in content:
            return _json(
                {
                    "status": "error",
                    "message": f"Target snippet 'old_text' was not found in '{path.name}'",
                }
            )

        updated = content.replace(old_text, new_text, 1)
        path.write_text(updated, encoding="utf-8")
        return _json(
            {
                "status": "success",
                "action": "edit",
                "path": str(path),
                "message": f"Successfully updated '{path.name}'",
            }
        )

    def delete_path_payload(self, args: dict[str, Any]) -> str:
        path_str = (args.get("path") or "").strip()
        confirmed = bool(args.get("confirmed", False))
        if not path_str:
            raise ValueError("Target path is required")

        path = self._checked_path(path_str)
        if not path.exists():
            return _json({"status": "not_found", "path": str(path)})

        if not confirmed:
            target_type = "folder" if path.is_dir() else "file"
            return _json(
                {
                    "status": "confirmation_required",
                    "action": "delete",
                    "path": str(path),
                    "message": (
                        f"Deleting {target_type} '{path.name}' is permanent and requires your verbal "
                        "confirmation. Please ask the user 'Are you sure you want to delete this?' "
                        "and proceed with confirmed=true only upon verbal approval."
                    ),
                }
            )

        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()

        return _json(
            {
                "status": "success",
                "action": "delete",
                "path": str(path),
                "message": f"Successfully deleted '{path.name}'",
            }
        )

    def create_zip_payload(self, args: dict[str, Any]) -> str:
        source_str = (args.get("source_path") or "").strip()
        output_str = (args.get("output_path") or "").strip()
        if not source_str:
            raise ValueError("Source path is required to create zip")

        source = self._checked_path(source_str)
        if not source.exists():
            raise FileNotFoundError(f"Source '{source_str}' not found")

        if output_str:
            output_zip = self._checked_path(output_str)
        else:
            output_zip = source.parent / f"{source.stem}.zip"

        output_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(output_zip, "w", zipfile.ZIP_DEFLATED) as zf:
            if source.is_file():
                zf.write(source, arcname=source.name)
            else:
                for root, _, files in os.walk(source):
                    for file in files:
                        full_file = Path(root) / file
                        arcname = full_file.relative_to(source.parent)
                        zf.write(full_file, arcname=str(arcname))

        return _json(
            {
                "status": "success",
                "action": "create_zip",
                "source_path": str(source),
                "zip_path": str(output_zip),
                "size_bytes": output_zip.stat().st_size,
            }
        )

