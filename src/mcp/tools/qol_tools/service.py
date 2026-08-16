"""Quality of Life (QoL) System Health & Utility Tool Service."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any
import psutil

from src.logging import get_logger

logger = get_logger()


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


class QoLService:
    """Provides system diagnostics, hardware health, and daily developer utility conversions."""

    def get_system_health_payload(self, _args: dict[str, Any] | None = None) -> str:
        """Get live CPU, RAM, Disk, and Battery utilization metrics."""
        try:
            cpu_percent = psutil.cpu_percent(interval=0.2)
            cpu_count = psutil.cpu_count(logical=True)
            
            mem = psutil.virtual_memory()
            ram_used_gb = round(mem.used / (1024 ** 3), 2)
            ram_total_gb = round(mem.total / (1024 ** 3), 2)
            ram_percent = mem.percent

            disk = psutil.disk_usage("C:\\" if os.name == "nt" else "/")
            disk_free_gb = round(disk.free / (1024 ** 3), 2)
            disk_total_gb = round(disk.total / (1024 ** 3), 2)
            disk_percent = disk.percent

            # Battery status (if present)
            battery_info = None
            battery = psutil.sensors_battery()
            if battery:
                battery_info = {
                    "percent": battery.percent,
                    "power_plugged": battery.power_plugged,
                }

            # Top 3 resource-consuming processes
            top_processes = []
            for p in sorted(
                psutil.process_iter(["name", "cpu_percent", "memory_percent"]),
                key=lambda p: p.info.get("memory_percent") or 0.0,
                reverse=True,
            )[:3]:
                top_processes.append({
                    "name": p.info.get("name"),
                    "memory_percent": round(p.info.get("memory_percent") or 0.0, 1),
                })

            status_summary = "Optimal"
            if cpu_percent > 85 or ram_percent > 90:
                status_summary = "High Load"

            return _json({
                "status": "success",
                "overall_health": status_summary,
                "cpu": {
                    "usage_percent": cpu_percent,
                    "core_count": cpu_count,
                },
                "ram": {
                    "used_gb": ram_used_gb,
                    "total_gb": ram_total_gb,
                    "usage_percent": ram_percent,
                },
                "disk": {
                    "free_gb": disk_free_gb,
                    "total_gb": disk_total_gb,
                    "usage_percent": disk_percent,
                },
                "battery": battery_info,
                "top_memory_processes": top_processes,
            })
        except Exception as e:
            logger.warning("System health query failed: %s", e)
            return _json({"status": "error", "message": f"Failed to inspect system health: {e}"})

    def convert_units_payload(self, args: dict[str, Any]) -> str:
        """Convert units across Temperature, Data Size, Length, and Weight."""
        try:
            val = float(args.get("value", 1.0))
        except (ValueError, TypeError):
            val = 1.0
        from_u = (args.get("from_unit") or "").strip().lower()
        to_u = (args.get("to_unit") or "").strip().lower()

        # 1. Temperature (c, f, k)
        if from_u in ("c", "celsius") and to_u in ("f", "fahrenheit"):
            res = (val * 9 / 5) + 32
            return _json({"status": "success", "from": f"{val} °C", "to": f"{round(res, 2)} °F"})
        if from_u in ("f", "fahrenheit") and to_u in ("c", "celsius"):
            res = (val - 32) * 5 / 9
            return _json({"status": "success", "from": f"{val} °F", "to": f"{round(res, 2)} °C"})

        # 2. Digital Storage (bytes, kb, mb, gb, tb)
        storage_map = {"bytes": 1, "b": 1, "kb": 1024, "mb": 1024**2, "gb": 1024**3, "tb": 1024**4}
        if from_u in storage_map and to_u in storage_map:
            bytes_val = val * storage_map[from_u]
            target_val = bytes_val / storage_map[to_u]
            return _json({"status": "success", "from": f"{val} {from_u.upper()}", "to": f"{round(target_val, 4)} {to_u.upper()}"})

        # 3. Length (m, km, miles, feet)
        length_map = {"m": 1.0, "km": 1000.0, "miles": 1609.34, "feet": 0.3048, "cm": 0.01, "inches": 0.0254}
        if from_u in length_map and to_u in length_map:
            m_val = val * length_map[from_u]
            target_val = m_val / length_map[to_u]
            return _json({"status": "success", "from": f"{val} {from_u}", "to": f"{round(target_val, 3)} {to_u}"})

        # 4. Weight (kg, lbs, grams, oz)
        weight_map = {"kg": 1.0, "lbs": 0.453592, "grams": 0.001, "oz": 0.0283495}
        if from_u in weight_map and to_u in weight_map:
            kg_val = val * weight_map[from_u]
            target_val = kg_val / weight_map[to_u]
            return _json({"status": "success", "from": f"{val} {from_u}", "to": f"{round(target_val, 3)} {to_u}"})

        return _json({
            "status": "error",
            "message": f"Conversion from '{from_u}' to '{to_u}' is not supported.",
        })

    def get_recent_logs_payload(self, args: dict[str, Any] | None = None) -> str:
        """Fetch the most recent application log lines."""
        lines_count = max(5, min(int((args or {}).get("lines", 30)), 100))
        log_file = Path.cwd() / "logs" / "app.log"
        if not log_file.exists():
            return _json({"status": "error", "message": "No app.log found yet."})

        try:
            content = log_file.read_text(encoding="utf-8", errors="ignore").splitlines()
            recent = content[-lines_count:]
            return _json({
                "status": "success",
                "log_file": str(log_file),
                "total_lines_returned": len(recent),
                "logs": recent,
            })
        except Exception as e:
            return _json({"status": "error", "message": f"Failed to read logs: {e}"})

    def get_crash_reports_payload(self, _args: dict[str, Any] | None = None) -> str:
        """Inspect recorded crash reports and recent sessions."""
        try:
            from src.logging.crash_reporter import CrashReporter
            reporter = CrashReporter.get_instance()
            history = reporter.get_session_history()
            crash_files = list(reporter.crash_dir.glob("*.json"))
            latest_crash = None
            if crash_files:
                latest_crash_file = max(crash_files, key=lambda f: f.stat().st_mtime)
                latest_crash = json.loads(latest_crash_file.read_text(encoding="utf-8"))

            return _json({
                "status": "success",
                "total_crashes_recorded": len(crash_files),
                "recent_sessions": history[-5:],
                "latest_crash_report": latest_crash,
            })
        except Exception as e:
            return _json({"status": "error", "message": f"Failed to inspect crash reports: {e}"})
