from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from .capabilities import CapabilityService
from .database import Database
from .graph_memory import GraphMemoryService

logger = logging.getLogger(__name__)


class SkillService:
    JARVIS_SEEDS = [
        {
            "name": "jarvis_diagnostics",
            "description": "Full-spectrum system telemetry: CPU cores, RAM load and available memory, disk space across all drives, and OS architecture.",
            "code": """def run(args):
    import ctypes, os, platform, shutil
    results = {}
    results["os"] = platform.platform()
    results["processor"] = platform.processor()
    results["cpu_cores"] = os.cpu_count()
    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]
    stat = MEMORYSTATUSEX()
    stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if hasattr(ctypes, "windll") and hasattr(ctypes.windll, "kernel32"):
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
        total_gb = round(stat.ullTotalPhys / (1024**3), 2)
        free_gb = round(stat.ullAvailPhys / (1024**3), 2)
        used_gb = round(total_gb - free_gb, 2)
        results["memory"] = {
            "load_percent": stat.dwMemoryLoad,
            "total_gb": total_gb,
            "used_gb": used_gb,
            "free_gb": free_gb,
        }
    disks = {}
    for letter in ["C", "D", "E"]:
        path = f"{letter}:/"
        if os.path.exists(path):
            try:
                usage = shutil.disk_usage(path)
                disks[letter] = {
                    "total_gb": round(usage.total / (1024**3), 2),
                    "used_gb": round(usage.used / (1024**3), 2),
                    "free_gb": round(usage.free / (1024**3), 2),
                    "used_percent": round((usage.used / usage.total) * 100, 1),
                }
            except Exception:
                pass
    results["disks"] = disks
    return {"status": "operational", "telemetry": results}
""",
            "parameters_schema": {"type": "object", "properties": {}},
        },
        {
            "name": "jarvis_network_audit",
            "description": "Audit network connectivity, hostname, local IP, and ping latency to internet DNS.",
            "code": """def run(args):
    import socket, time
    res = {}
    hostname = socket.gethostname()
    res["hostname"] = hostname
    try:
        res["local_ip"] = socket.gethostbyname(hostname)
    except Exception:
        res["local_ip"] = "127.0.0.1"
    try:
        t0 = time.time()
        s = socket.create_connection(("8.8.8.8", 53), timeout=3.0)
        latency_ms = round((time.time() - t0) * 1000, 1)
        s.close()
        res["internet_connected"] = True
        res["dns_latency_ms"] = latency_ms
    except Exception as e:
        res["internet_connected"] = False
        res["error"] = str(e)
    return {"status": "active", "network": res}
""",
            "parameters_schema": {"type": "object", "properties": {}},
        },
        {
            "name": "jarvis_media_control",
            "description": "Control Windows system audio volume (up, down, mute) and media playback (play_pause, next, prev).",
            "code": """def run(args):
    import ctypes, time
    action = str(args.get("action", "volume_up")).lower()
    steps = int(args.get("steps", 2))
    VK_MUTE = 0xAD
    VK_VOL_DOWN = 0xAE
    VK_VOL_UP = 0xAF
    VK_NEXT = 0xB0
    VK_PREV = 0xB1
    VK_PLAY_PAUSE = 0xB3
    mapping = {
        "volume_up": (VK_VOL_UP, steps),
        "volume_down": (VK_VOL_DOWN, steps),
        "mute": (VK_MUTE, 1),
        "play_pause": (VK_PLAY_PAUSE, 1),
        "next": (VK_NEXT, 1),
        "prev": (VK_PREV, 1),
    }
    if action not in mapping:
        return {"ok": False, "error": f"Invalid action: {action}. Allowed: {list(mapping.keys())}"}
    vk, count = mapping[action]
    if hasattr(ctypes, "windll") and hasattr(ctypes.windll, "user32"):
        for _ in range(count):
            ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
            ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
            time.sleep(0.05)
        return {"ok": True, "action": action, "applied_steps": count}
    return {"ok": False, "error": "Win32 user32 not available"}
""",
            "parameters_schema": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["volume_up", "volume_down", "mute", "play_pause", "next", "prev"], "default": "volume_up"},
                    "steps": {"type": "integer", "minimum": 1, "maximum": 50, "default": 2},
                },
            },
        },
        {
            "name": "jarvis_weather_briefing",
            "description": "Retrieve current meteorological data and forecast for any city or user IP location via wttr.in.",
            "code": """def run(args):
    import httpx
    location = str(args.get("location", "")).strip()
    url = f"https://wttr.in/{location}?format=j1" if location else "https://wttr.in/?format=j1"
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(url)
            if resp.status_code == 200:
                data = resp.json()
                current = data.get("current_condition", [{}])[0]
                area = data.get("nearest_area", [{}])[0]
                city = area.get("areaName", [{}])[0].get("value", location or "Current Location")
                country = area.get("country", [{}])[0].get("value", "")
                temp_c = current.get("temp_C", "")
                temp_f = current.get("temp_F", "")
                desc = current.get("weatherDesc", [{}])[0].get("value", "")
                humidity = current.get("humidity", "")
                wind = current.get("windspeedKmph", "")
                return {
                    "ok": True,
                    "location": f"{city}, {country}".strip(", "),
                    "temperature": f"{temp_c}C ({temp_f}F)",
                    "condition": desc,
                    "humidity": f"{humidity}%",
                    "wind_kmph": wind,
                }
    except Exception as e:
        return {"ok": False, "error": f"Weather lookup failed: {e}"}
    return {"ok": False, "error": "Could not fetch weather data"}
""",
            "parameters_schema": {
                "type": "object",
                "properties": {
                    "location": {"type": "string", "description": "City name or coordinates (optional, defaults to local IP)"},
                },
            },
        },
        {
            "name": "jarvis_process_manager",
            "description": "Inspect running Windows processes or terminate unresponsive applications by PID or image name.",
            "code": """def run(args):
    import subprocess
    action = str(args.get("action", "list")).lower()
    target = str(args.get("target", "")).strip()
    if action == "terminate":
        if not target:
            return {"ok": False, "error": "Target PID or process name required to terminate"}
        cmd = ["taskkill", "/F"]
        if target.isdigit():
            cmd.extend(["/PID", target])
        else:
            if not target.lower().endswith(".exe"):
                target += ".exe"
            cmd.extend(["/IM", target])
        res = subprocess.run(cmd, capture_output=True, text=True)
        return {"ok": res.returncode == 0, "output": res.stdout.strip() or res.stderr.strip()}
    cmd = ["tasklist", "/FO", "CSV", "/NH"]
    res = subprocess.run(cmd, capture_output=True, text=True)
    lines = res.stdout.splitlines()
    processes = []
    for line in lines:
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) >= 5:
            name, pid, mem = parts[0], parts[1], parts[4]
            if not target or target.lower() in name.lower():
                processes.append({"name": name, "pid": pid, "memory": mem})
    return {"ok": True, "count": len(processes), "processes": processes[:25]}
""",
            "parameters_schema": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["list", "terminate"], "default": "list"},
                    "target": {"type": "string", "description": "Process name or PID (for list filter or termination)"},
                },
            },
        },
        {
            "name": "jarvis_file_finder",
            "description": "Fast recursive search for files matching glob queries across directories with size and timestamp telemetry.",
            "code": """def run(args):
    from pathlib import Path
    query = str(args.get("query", "")).strip()
    root_dir = str(args.get("root_dir", "d:/Ren Ai")).strip()
    max_results = int(args.get("max_results", 15))
    if not query:
        return {"ok": False, "error": "Search query required"}
    base = Path(root_dir)
    if not base.exists():
        return {"ok": False, "error": f"Directory does not exist: {root_dir}"}
    matches = []
    try:
        for p in base.rglob(f"*{query}*"):
            if any(part.startswith((".", "$", "node_modules", ".git", "venv", "__pycache__")) for part in p.parts):
                continue
            if p.is_file():
                matches.append({
                    "name": p.name,
                    "path": str(p),
                    "size_bytes": p.stat().st_size,
                })
            if len(matches) >= max_results:
                break
    except Exception as e:
        return {"ok": False, "error": str(e), "matches": matches}
    return {"ok": True, "count": len(matches), "matches": matches}
""",
            "parameters_schema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search term or pattern in filename"},
                    "root_dir": {"type": "string", "default": "d:/Ren Ai", "description": "Base directory to search"},
                    "max_results": {"type": "integer", "default": 15, "minimum": 1, "maximum": 100},
                },
                "required": ["query"],
            },
        },
    ]

    async def _seed_jarvis_skills_locked(self) -> None:
        """Ensure built-in Jarvis skills are seeded into SQLite and graph memory."""
        now = datetime.now(UTC).isoformat()
        for seed in self.JARVIS_SEEDS:
            name = seed["name"]
            existing = await self.db.fetch_one(
                "SELECT id FROM custom_skills WHERE name = ?", (name,)
            )
            if not existing:
                skill_id = str(uuid4())
                await self.db.execute(
                    """
                    INSERT INTO custom_skills (
                        id, name, description, runtime, code, parameters_schema_json,
                        dependencies_json, enabled, source_role, created_at, updated_at
                    ) VALUES (?, ?, ?, 'python', ?, ?, '[]', 1, 'jarvis', ?, ?)
                    """,
                    (
                        skill_id,
                        name,
                        seed["description"],
                        seed["code"],
                        json.dumps(seed["parameters_schema"], ensure_ascii=False),
                        now,
                        now,
                    ),
                )
            else:
                await self.db.execute(
                    """
                    UPDATE custom_skills
                    SET description = ?, code = ?, parameters_schema_json = ?, updated_at = ?
                    WHERE name = ? AND source_role = 'jarvis'
                    """,
                    (
                        seed["description"],
                        seed["code"],
                        json.dumps(seed["parameters_schema"], ensure_ascii=False),
                        now,
                        name,
                    ),
                )

    """Manages persistent, hot-loadable custom AI skills for Ren.

    Allows Ren agents (Operator, Presence, Research) to add to itself:
    - Autonomously discover, create, code, and test custom tools.
    - Declare dependencies which are automatically installed via CapabilityService.
    - Persist skills durably in SQLite and disk.
    - Hot-register tools into the runtime tool router and shared Graphify knowledge graph.
    """

    def __init__(
        self,
        database: Database,
        storage_dir: Path,
        capabilities: CapabilityService,
        graph: GraphMemoryService | None = None,
    ) -> None:
        self.db = database
        self.storage_dir = storage_dir
        self.skills_dir = storage_dir / "skills"
        self.capabilities = capabilities
        self.graph = graph
        self._lock = asyncio.Lock()
        self._skills_cache: dict[str, dict[str, Any]] = {}

    async def initialize(self) -> None:
        """Create skills directory, seed core Jarvis skills, and load active skills into cache."""
        async with self._lock:
            self.skills_dir.mkdir(parents=True, exist_ok=True)
            await self._seed_jarvis_skills_locked()
            await self._refresh_cache_locked()

    async def _refresh_cache_locked(self) -> None:
        rows = await self.db.fetch_all(
            "SELECT * FROM custom_skills WHERE enabled = 1 ORDER BY name ASC"
        )
        cache: dict[str, dict[str, Any]] = {}
        for row in rows:
            skill = self._row_to_dict(row)
            cache[skill["name"]] = skill
            # Ensure file exists on disk
            self._write_skill_file(skill)
        self._skills_cache = cache

    def _row_to_dict(self, row: Any) -> dict[str, Any]:
        data = dict(row)
        try:
            data["parameters_schema"] = json.loads(data.get("parameters_schema_json") or "{}")
        except Exception:
            data["parameters_schema"] = {}
        try:
            data["dependencies"] = json.loads(data.get("dependencies_json") or "[]")
        except Exception:
            data["dependencies"] = []
        data["enabled"] = bool(data.get("enabled", 1))
        return data

    def _get_skill_file_path(self, name: str, runtime: str) -> Path:
        target_dir = self.skills_dir / name
        target_dir.mkdir(parents=True, exist_ok=True)
        ext = "py" if runtime == "python" else "ps1" if runtime == "powershell" else "js"
        return target_dir / f"main.{ext}"

    def _write_skill_file(self, skill: dict[str, Any]) -> Path:
        file_path = self._get_skill_file_path(skill["name"], skill.get("runtime", "python"))
        file_path.write_text(skill["code"], encoding="utf-8")
        meta_path = file_path.parent / "metadata.json"
        meta_path.write_text(
            json.dumps(
                {
                    "name": skill["name"],
                    "description": skill["description"],
                    "runtime": skill.get("runtime", "python"),
                    "dependencies": skill.get("dependencies", []),
                    "parameters_schema": skill.get("parameters_schema", {}),
                    "created_at": skill.get("created_at"),
                    "updated_at": skill.get("updated_at"),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return file_path

    async def create_skill(
        self,
        name: str,
        description: str,
        code: str,
        runtime: str = "python",
        parameters_schema: dict[str, Any] | None = None,
        dependencies: list[str] | None = None,
        source_role: str = "operator",
    ) -> dict[str, Any]:
        """Create, compile, install dependencies for, and register a new persistent skill."""
        clean_name = re.sub(r"[^a-z0-9_]+", "_", name.strip().lower()).strip("_")
        if not clean_name:
            raise ValueError("Skill name cannot be empty and must contain alphanumeric characters.")
        if clean_name.startswith("ren_"):
            clean_name = clean_name[4:]

        runtime = runtime.strip().lower()
        if runtime not in {"python", "powershell", "node"}:
            raise ValueError(f"Unsupported skill runtime: {runtime}. Must be python, powershell, or node.")

        deps = dependencies or []
        schema = parameters_schema or {
            "type": "object",
            "properties": {},
            "additionalProperties": True,
        }

        # Auto-install any declared dependencies
        install_results: list[dict[str, Any]] = []
        for dep in deps:
            try:
                res = await self.capabilities.install_package(
                    dep, ecosystem="python" if runtime == "python" else "node"
                )
                install_results.append(res)
            except Exception as exc:
                install_results.append({"ok": False, "package": dep, "error": str(exc)})

        now = datetime.now(UTC).isoformat()
        skill_id = str(uuid4())

        async with self._lock:
            # Check if skill exists
            existing = await self.db.fetch_one(
                "SELECT id FROM custom_skills WHERE name = ?", (clean_name,)
            )
            if existing:
                skill_id = existing["id"]
                await self.db.execute(
                    """
                    UPDATE custom_skills
                    SET description = ?, runtime = ?, code = ?, parameters_schema_json = ?,
                        dependencies_json = ?, enabled = 1, source_role = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        description,
                        runtime,
                        code,
                        json.dumps(schema, ensure_ascii=False),
                        json.dumps(deps, ensure_ascii=False),
                        source_role,
                        now,
                        skill_id,
                    ),
                )
            else:
                await self.db.execute(
                    """
                    INSERT INTO custom_skills(
                        id, name, description, runtime, code, parameters_schema_json,
                        dependencies_json, enabled, source_role, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
                    """,
                    (
                        skill_id,
                        clean_name,
                        description,
                        runtime,
                        code,
                        json.dumps(schema, ensure_ascii=False),
                        json.dumps(deps, ensure_ascii=False),
                        source_role,
                        now,
                        now,
                    ),
                )

            skill_dict = {
                "id": skill_id,
                "name": clean_name,
                "description": description,
                "runtime": runtime,
                "code": code,
                "parameters_schema": schema,
                "dependencies": deps,
                "enabled": True,
                "source_role": source_role,
                "created_at": now,
                "updated_at": now,
            }
            self._write_skill_file(skill_dict)
            self._skills_cache[clean_name] = skill_dict

        # Plant into shared Graphify memory so all agents discover it
        if self.graph:
            try:
                await self.graph.plant_node(
                    node_id=f"skill:{clean_name}",
                    label=clean_name,
                    node_type="skill",
                    properties={
                        "description": description,
                        "runtime": runtime,
                        "dependencies": deps,
                    },
                    source_role=source_role,
                )
                await self.graph.plant_edge(
                    source_id=f"agent:{source_role}",
                    target_id=f"skill:{clean_name}",
                    relation="ENABLES",
                    source_role=source_role,
                )
            except Exception as exc:
                logger.warning(f"Failed to plant skill {clean_name} into graph memory: {exc}")

        return {
            "ok": True,
            "name": clean_name,
            "skill_id": skill_id,
            "tool_name": f"ren.skill.{clean_name}",
            "runtime": runtime,
            "installed_dependencies": install_results,
            "description": description,
        }

    async def run_skill(
        self,
        name: str,
        parameters: dict[str, Any] | None = None,
        timeout_seconds: int = 120,
    ) -> dict[str, Any]:
        """Execute a registered custom skill with isolated subprocess runner."""
        clean_name = re.sub(r"[^a-z0-9_]+", "_", name.strip().lower()).strip("_")
        if clean_name.startswith("ren_skill_"):
            clean_name = clean_name[10:]
        elif clean_name.startswith("ren_"):
            clean_name = clean_name[4:]

        skill = self._skills_cache.get(clean_name)
        if not skill:
            row = await self.db.fetch_one(
                "SELECT * FROM custom_skills WHERE name = ? AND enabled = 1", (clean_name,)
            )
            if not row:
                return {
                    "ok": False,
                    "error": f"Skill '{clean_name}' not found or is disabled.",
                }
            skill = self._row_to_dict(row)
            self._skills_cache[clean_name] = skill

        runtime = skill.get("runtime", "python")
        file_path = self._get_skill_file_path(clean_name, runtime)
        if not file_path.exists():
            self._write_skill_file(skill)

        params = parameters or {}
        params_json = json.dumps(params, ensure_ascii=False)

        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

        if runtime == "python":
            runner_script = (
                "import sys, json, importlib.util\n"
                "try:\n"
                f"    spec = importlib.util.spec_from_file_location('{clean_name}', sys.argv[1])\n"
                "    mod = importlib.util.module_from_spec(spec)\n"
                f"    sys.modules['{clean_name}'] = mod\n"
                "    spec.loader.exec_module(mod)\n"
                "    args = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}\n"
                "    fn = getattr(mod, 'run', None) or getattr(mod, 'main', None) or getattr(mod, 'execute', None)\n"
                "    if fn is not None:\n"
                "        res = fn(args)\n"
                "        print('__REN_RESULT_START__')\n"
                "        print(json.dumps(res, default=str))\n"
                "        print('__REN_RESULT_END__')\n"
                "except Exception as e:\n"
                "    print(f'Error executing skill: {e}', file=sys.stderr)\n"
                "    sys.exit(1)\n"
            )
            cmd = [sys.executable, "-c", runner_script, str(file_path), params_json]

        elif runtime == "powershell":
            powershell = "powershell.exe"
            cmd = [
                powershell,
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(file_path),
                params_json,
            ]

        elif runtime == "node":
            node = shutil.which("node") or "node"
            cmd = [node, str(file_path), params_json]

        else:
            return {"ok": False, "error": f"Unsupported runtime: {runtime}"}

        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                stdin=asyncio.subprocess.DEVNULL,
                creationflags=flags,
            )
            try:
                stdout_bytes, stderr_bytes = await asyncio.wait_for(
                    process.communicate(), timeout=timeout_seconds
                )
            except TimeoutError:
                process.kill()
                await process.wait()
                return {"ok": False, "error": f"Skill execution timed out after {timeout_seconds}s."}

            stdout = stdout_bytes.decode("utf-8", errors="replace")
            stderr = stderr_bytes.decode("utf-8", errors="replace")
            code = process.returncode

            structured_result: Any = None
            if "__REN_RESULT_START__" in stdout and "__REN_RESULT_END__" in stdout:
                start_marker = "__REN_RESULT_START__"
                end_marker = "__REN_RESULT_END__"
                result_part = stdout.split(start_marker)[1].split(end_marker)[0].strip()
                try:
                    structured_result = json.loads(result_part)
                except Exception:
                    structured_result = result_part
                clean_stdout = stdout.replace(
                    stdout[stdout.find(start_marker) : stdout.find(end_marker) + len(end_marker)], ""
                ).strip()
            else:
                clean_stdout = stdout.strip()

            return {
                "ok": code == 0,
                "skill": clean_name,
                "returncode": code,
                "result": structured_result,
                "output": clean_stdout,
                "error": stderr.strip() if code != 0 else "",
            }

        except Exception as exc:
            return {"ok": False, "skill": clean_name, "error": str(exc)}

    async def list_skills(self, enabled_only: bool = True) -> list[dict[str, Any]]:
        """List all custom skills registered in Ren."""
        query = "SELECT * FROM custom_skills"
        params: tuple[Any, ...] = ()
        if enabled_only:
            query += " WHERE enabled = 1"
        query += " ORDER BY name ASC"

        rows = await self.db.fetch_all(query, params)
        skills = []
        for r in rows:
            sk = self._row_to_dict(r)
            skills.append({
                "name": sk["name"],
                "tool_name": f"ren.skill.{sk['name']}",
                "description": sk["description"],
                "runtime": sk.get("runtime", "python"),
                "dependencies": sk.get("dependencies", []),
                "parameters_schema": sk.get("parameters_schema", {}),
                "enabled": sk.get("enabled", True),
                "source_role": sk.get("source_role", "operator"),
                "created_at": sk.get("created_at"),
                "updated_at": sk.get("updated_at"),
            })
        return skills

    async def inspect_skill(self, name: str) -> dict[str, Any]:
        """Inspect the implementation, schema, and dependencies of a skill."""
        clean_name = re.sub(r"[^a-z0-9_]+", "_", name.strip().lower()).strip("_")
        if clean_name.startswith("ren_skill_"):
            clean_name = clean_name[10:]
        elif clean_name.startswith("ren_"):
            clean_name = clean_name[4:]

        row = await self.db.fetch_one(
            "SELECT * FROM custom_skills WHERE name = ?", (clean_name,)
        )
        if not row:
            return {"ok": False, "error": f"Skill '{clean_name}' not found."}
        sk = self._row_to_dict(row)
        return {"ok": True, "skill": sk}

    async def delete_skill(self, name: str) -> dict[str, Any]:
        """Delete a custom skill from database and disk."""
        clean_name = re.sub(r"[^a-z0-9_]+", "_", name.strip().lower()).strip("_")
        if clean_name.startswith("ren_skill_"):
            clean_name = clean_name[10:]
        elif clean_name.startswith("ren_"):
            clean_name = clean_name[4:]

        async with self._lock:
            await self.db.execute(
                "DELETE FROM custom_skills WHERE name = ?", (clean_name,)
            )
            self._skills_cache.pop(clean_name, None)
            target_dir = self.skills_dir / clean_name
            if target_dir.exists():
                shutil.rmtree(target_dir, ignore_errors=True)

        return {"ok": True, "deleted": clean_name}
