from __future__ import annotations

import asyncio
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx



CommandRunner = Callable[[list[str], int], Awaitable[dict[str, Any]]]
ExecutableLookup = Callable[[str], str | None]


@dataclass(frozen=True, slots=True)
class CapabilitySpec:
    id: str
    title: str
    description: str
    executables: tuple[str, ...] = ()
    modules: tuple[str, ...] = ()
    local_patterns: tuple[str, ...] = ()
    winget_id: str | None = None
    auto_install: bool = False
    user_action: str = ""


class CapabilityService:
    """Discover and provision a small, auditable set of local capabilities."""

    SPECS = (
        CapabilitySpec(
            "desktop_automation",
            "Windows desktop automation",
            "Ren Shell semantic UI Automation, input, overlays, and screen context.",
        ),
        CapabilitySpec(
            "browser_automation",
            "Isolated browser automation",
            "Ren's isolated Playwright browser and public web research tools.",
            modules=("playwright",),
        ),
        CapabilitySpec(
            "workspace",
            "Managed artifact workspace",
            "Path-confined local artifact read, write, search, and presentation.",
        ),
        CapabilitySpec(
            "git",
            "Git",
            "Source history, diffs, isolated worktrees, and reversible patches.",
            executables=("git",),
            winget_id="Git.Git",
            auto_install=True,
        ),
        CapabilitySpec(
            "codex",
            "OpenAI Codex CLI",
            "Authenticated coding-agent delegation and Ren self-editing.",
            executables=("codex.cmd", "codex.exe", "codex"),
            user_action="Install the official Codex CLI, then run `codex login` and complete the browser flow.",
        ),
        CapabilitySpec(
            "agy",
            "Google Antigravity CLI",
            "Headless Antigravity agent runs for the company and project-quality loop.",
            executables=("agy.exe", "agy"),
            user_action="Install with `irm https://antigravity.google/cli/install.ps1 | iex`, then run `agy` once to sign in with your Google account.",
        ),
        CapabilitySpec(
            "python",
            "Python 3.12+",
            "Python development, tests, scripts, and Ren Core.",
            executables=("python", "py"),
            winget_id="Python.Python.3.12",
            auto_install=True,
        ),
        CapabilitySpec(
            "dotnet",
            ".NET SDK",
            "C#, WPF, build, and test workflows for Ren Shell.",
            executables=("dotnet",),
            winget_id="Microsoft.DotNet.SDK.10",
            auto_install=True,
        ),
        CapabilitySpec(
            "node",
            "Node.js",
            "Node and npm-based integrations and sidecars.",
            executables=("node",),
            winget_id="OpenJS.NodeJS.LTS",
            auto_install=True,
        ),
        CapabilitySpec(
            "docker",
            "Docker Desktop",
            "Fail-closed isolated execution and the WhatsApp sidecar.",
            executables=("docker",),
            winget_id="Docker.DockerDesktop",
            user_action="Docker Desktop requires license acceptance, virtualization support, and may require elevation or a restart.",
        ),
        CapabilitySpec(
            "ffmpeg",
            "FFmpeg",
            "Audio and video inspection, conversion, and encoding.",
            executables=("ffmpeg",),
            winget_id="Gyan.FFmpeg",
            auto_install=True,
        ),
        CapabilitySpec(
            "imagemagick",
            "ImageMagick",
            "Deterministic raster image inspection and conversion.",
            executables=("magick",),
            winget_id="ImageMagick.ImageMagick",
            auto_install=True,
        ),
        CapabilitySpec(
            "pandoc",
            "Pandoc",
            "Document-format conversion for Markdown and office-style artifacts.",
            executables=("pandoc",),
            winget_id="JohnMacFarlane.Pandoc",
            auto_install=True,
        ),
        CapabilitySpec(
            "archive",
            "7-Zip",
            "Archive inspection, extraction, and packaging.",
            executables=("7z", "7zz"),
            winget_id="7zip.7zip",
            auto_install=True,
        ),
        CapabilitySpec(
            "ripgrep",
            "ripgrep",
            "Fast repository and text search.",
            executables=("rg",),
            winget_id="BurntSushi.ripgrep.MSVC",
            auto_install=True,
        ),
        CapabilitySpec(
            "blender",
            "Blender",
            "3D modeling, rendering, VRM preparation, and asset validation.",
            executables=("blender",),
            local_patterns=(".tools/blender-*/blender.exe",),
            winget_id="BlenderFoundation.Blender",
            auto_install=True,
        ),
        CapabilitySpec(
            "graphify",
            "Graphify Knowledge Graph Memory",
            "Deterministic AST parsing, graph memory, and persistent work reflection.",
            modules=("graphify", "networkx"),
            auto_install=True,
        ),
        CapabilitySpec(
            "godot",
            "Godot",
            "Godot project editing, import, and headless validation.",
            executables=("godot", "godot4"),
            local_patterns=(".tools/godot-*/Godot*_console.exe", ".tools/godot-*/Godot*.exe"),
            winget_id="GodotEngine.GodotEngine",
            auto_install=True,
        ),
    )

    ALIASES = {
        "browser": ("browser_automation",),
        "browse": ("browser_automation",),
        "web": ("browser_automation",),
        "desktop": ("desktop_automation",),
        "windows": ("desktop_automation",),
        "files": ("workspace",),
        "coding": ("codex", "git"),
        "code": ("codex", "git"),
        "antigravity": ("agy",),
        "agy": ("agy",),
        "company": ("agy", "git"),
        "quality": ("agy", "git"),
        "self_edit": ("codex", "git", "python", "dotnet"),
        "self-edit": ("codex", "git", "python", "dotnet"),
        "self_improvement": ("codex", "git", "python", "dotnet"),
        "csharp": ("dotnet",),
        ".net": ("dotnet",),
        "javascript": ("node",),
        "npm": ("node",),
        "video": ("ffmpeg",),
        "audio": ("ffmpeg",),
        "image": ("imagemagick",),
        "images": ("imagemagick",),
        "document": ("pandoc",),
        "documents": ("pandoc",),
        "pdf": ("pandoc",),
        "zip": ("archive",),
        "3d": ("blender",),
        "vrm": ("blender",),
        "game": ("godot",),
        "sandbox": ("docker",),
        "container": ("docker",),
        "graphify": ("graphify",),
        "knowledge_graph": ("graphify",),
        "shared_memory": ("graphify",),
    }

    GOAL_RULES = (
        (("self edit", "self-edit", "improve yourself", "own code"), "self_edit"),
        (("code", "coding", "bug", "refactor", "repository", "source"), "coding"),
        (("website", "browser", "browse", "web page"), "browser"),
        (("desktop", "click", "window", "screen"), "desktop"),
        (("video", "transcode", "movie"), "video"),
        (("audio", "sound", "music"), "audio"),
        (("image", "photo", "picture"), "image"),
        (("document", "docx", "markdown conversion"), "document"),
        (("archive", "zip", "7z"), "zip"),
        (("blender", "3d", "vrm"), "3d"),
        (("godot", "game project"), "game"),
        (("docker", "container", "sandbox"), "sandbox"),
    )

    def __init__(
        self,
        project_root: Path,
        *,
        executable_lookup: ExecutableLookup = shutil.which,
        runner: CommandRunner | None = None,
    ) -> None:
        self.project_root = project_root.resolve()
        self._which = executable_lookup
        self._search_winget_links = executable_lookup is shutil.which
        self._runner = runner or self._run_command
        self._specs = {spec.id: spec for spec in self.SPECS}
        self.bin_dir = self.project_root / ".tools" / "bin"
        self.packages_dir = self.project_root / ".tools" / "packages"

    async def status(self) -> dict[str, Any]:
        items = [self._probe(spec) for spec in self.SPECS]
        return {
            "ok": True,
            "policy": "curated allowlist; no model-supplied install commands",
            "capabilities": items,
            "available": [item["id"] for item in items if item["available"]],
            "missing": [item["id"] for item in items if not item["available"]],
        }

    async def assess(
        self, goal: str, required: list[str] | None = None
    ) -> dict[str, Any]:
        inferred, matched_rules = self._requirements(goal, required or [])
        items = [self._probe(self._specs[item]) for item in inferred]
        unknown = [item for item in required or [] if not self._expand(item)]
        missing = [item for item in items if not item["available"]]
        return {
            "ok": True,
            "goal": goal.strip()[:2000],
            "requirements": inferred,
            "matched_rules": matched_rules,
            "unknown_requirements": unknown,
            "capabilities": items,
            "missing": [item["id"] for item in missing],
            "can_execute_now": not missing and not unknown,
            "installable_missing": [
                item["id"] for item in missing if item["auto_install"]
            ],
            "needs_user_action": [
                item["id"]
                for item in missing
                if not item["auto_install"] and item["user_action"]
            ],
            "note": (
                "No specialized local capability was inferred; Ren can begin with its built-in tools."
                if not inferred
                else "Capability inference is a preflight aid; the executing agent must still verify task-specific access and results."
            ),
        }

    async def ensure(
        self,
        goal: str,
        required: list[str] | None = None,
        *,
        install_missing: bool = True,
    ) -> dict[str, Any]:
        before = await self.assess(goal, required)
        installations: list[dict[str, Any]] = []
        if install_missing:
            for capability in before["installable_missing"][:8]:
                installations.append(await self.install(capability))
        after = await self.assess(goal, required)
        return {
            "ok": bool(after["can_execute_now"]),
            "before": before,
            "installations": installations,
            "after": after,
            "next_step": (
                "Execute the requested task, then verify its result."
                if after["can_execute_now"]
                else "Report the remaining capability or user-action requirement; do not substitute an untrusted installer."
            ),
        }

    async def install(self, capability: str) -> dict[str, Any]:
        expanded = self._expand(capability)
        if len(expanded) != 1:
            raise ValueError("Install one concrete capability at a time")
        spec = self._specs[expanded[0]]
        current = self._probe(spec)
        if current["available"]:
            return {"ok": True, "state": "already_available", "capability": current}
        if spec.auto_install and spec.modules and not spec.winget_id:
            pkg_name = "graphifyy" if spec.id == "graphify" else spec.modules[0]
            res = await self.install_package(pkg_name, ecosystem="python")
            refreshed = self._probe(spec)
            return {
                "ok": res.get("ok", False),
                "state": "available" if refreshed["available"] else "install_failed",
                "capability": refreshed,
                "installer": "pip",
                "output": res.get("output", ""),
            }
        if not spec.auto_install or not spec.winget_id:
            return {
                "ok": False,
                "state": "user_action_required",
                "capability": current,
                "detail": spec.user_action or "This capability is not in Ren's automatic installer allowlist.",
            }
        winget = self._resolve_executable(("winget",))
        if not winget:
            return {
                "ok": False,
                "state": "installer_unavailable",
                "capability": current,
                "detail": "Windows Package Manager (winget) is unavailable.",
            }
        command = [
            winget,
            "install",
            "--id",
            spec.winget_id,
            "--exact",
            "--silent",
            "--accept-package-agreements",
            "--accept-source-agreements",
            "--disable-interactivity",
        ]
        result = await self._runner(command, 1200)
        refreshed = self._probe(spec)
        command_ok = int(result.get("returncode", -1)) == 0
        return {
            "ok": command_ok,
            "state": (
                "available"
                if refreshed["available"]
                else "installed_restart_required"
                if command_ok
                else "install_failed"
            ),
            "capability": refreshed,
            "installer": "winget",
            "package_id": spec.winget_id,
            "restart_required": command_ok and not refreshed["available"],
            "output": str(result.get("output", ""))[-4000:],
        }

    async def install_package(
        self, package: str, ecosystem: str = "auto"
    ) -> dict[str, Any]:
        """Autonomously install a Python, Node, Windows, Git, or URL package on demand."""
        pkg = package.strip()
        eco = ecosystem.strip().lower()

        # Determine URL / Git / Package
        is_url = pkg.startswith(("http://", "https://"))
        if is_url:
            if not re.match(r"^https?://[A-Za-z0-9\-_.~:/?#\[\]@!$&'()*+,;=%]+$", pkg):
                raise ValueError(f"Invalid URL: {pkg}")
            if eco == "auto":
                if pkg.endswith(".git") or "github.com" in pkg:
                    eco = "git"
                else:
                    eco = "url"
        else:
            if not re.match(r"^[A-Za-z0-9_\-\.\[\],<>=~/@^]+$", pkg):
                raise ValueError(f"Invalid package name: {pkg}")

        if eco == "auto":
            if (
                pkg.startswith("Microsoft.")
                or pkg.startswith("Git.")
                or pkg.startswith("7zip.")
                or pkg.startswith("OpenJS.")
                or pkg.startswith("Gyan.")
                or pkg.startswith("ImageMagick.")
                or pkg.startswith("JohnMacFarlane.")
                or pkg.startswith("BurntSushi.")
                or pkg.startswith("BlenderFoundation.")
                or pkg.startswith("GodotEngine.")
            ):
                eco = "winget"
            elif pkg.startswith("@"):
                eco = "node"
            else:
                eco = "python"

        if eco in {"python", "pip", "uv"}:
            uv_path = self._resolve_executable(("uv.exe", "uv"))
            if uv_path:
                command = [uv_path, "pip", "install", pkg]
            else:
                command = [sys.executable, "-m", "pip", "install", pkg]
            res = await self._runner(command, 600)
            code_ok = int(res.get("returncode", -1)) == 0
            return {
                "ok": code_ok,
                "package": pkg,
                "ecosystem": "python",
                "installer": "uv" if uv_path else "pip",
                "output": str(res.get("output", ""))[-3000:],
            }

        if eco in {"node", "npm"}:
            npm = self._resolve_executable(("npm.cmd", "npm"))
            if not npm:
                return {
                    "ok": False,
                    "package": pkg,
                    "ecosystem": "node",
                    "error": "Node.js npm is not installed or not found in PATH.",
                }
            command = [npm, "install", "-g", pkg]
            res = await self._runner(command, 600)
            code_ok = int(res.get("returncode", -1)) == 0
            return {
                "ok": code_ok,
                "package": pkg,
                "ecosystem": "node",
                "installer": "npm",
                "output": str(res.get("output", ""))[-3000:],
            }

        if eco == "winget":
            winget = self._resolve_executable(("winget",))
            if not winget:
                return {
                    "ok": False,
                    "package": pkg,
                    "ecosystem": "winget",
                    "error": "Windows Package Manager (winget) is unavailable.",
                }
            command = [
                winget,
                "install",
                "--id",
                pkg,
                "--exact",
                "--silent",
                "--accept-package-agreements",
                "--accept-source-agreements",
                "--disable-interactivity",
            ]
            res = await self._runner(command, 1200)
            code_ok = int(res.get("returncode", -1)) == 0
            return {
                "ok": code_ok,
                "package": pkg,
                "ecosystem": "winget",
                "installer": "winget",
                "output": str(res.get("output", ""))[-3000:],
            }

        if eco == "url":
            self.bin_dir.mkdir(parents=True, exist_ok=True)
            filename = pkg.rstrip("/").split("/")[-1].split("?")[0] or "downloaded_tool"
            dest_file = self.bin_dir / filename
            try:
                async with httpx.AsyncClient(timeout=120.0, follow_redirects=True) as client:
                    resp = await client.get(pkg)
                    resp.raise_for_status()
                    dest_file.write_bytes(resp.content)
            except Exception as exc:
                return {
                    "ok": False,
                    "package": pkg,
                    "ecosystem": "url",
                    "error": f"Failed to download package: {exc}",
                }

            extracted_dir: Path | None = None
            if filename.lower().endswith(".zip"):
                try:
                    extract_target = self.bin_dir / filename[:-4]
                    extract_target.mkdir(parents=True, exist_ok=True)
                    with zipfile.ZipFile(dest_file, "r") as zip_ref:
                        zip_ref.extractall(extract_target)
                    extracted_dir = extract_target
                except Exception as exc:
                    return {
                        "ok": False,
                        "package": pkg,
                        "ecosystem": "url",
                        "error": f"Downloaded but failed to extract zip: {exc}",
                    }

            current_path = os.environ.get("PATH", "")
            added_paths = [str(self.bin_dir)]
            if extracted_dir:
                added_paths.append(str(extracted_dir))
            for p in added_paths:
                if p not in current_path:
                    os.environ["PATH"] = f"{p}{os.pathsep}{os.environ.get('PATH', '')}"

            return {
                "ok": True,
                "package": pkg,
                "ecosystem": "url",
                "installed_path": str(extracted_dir or dest_file),
                "bin_dir": str(self.bin_dir),
            }

        if eco == "git":
            git = self._resolve_executable(("git",))
            if not git:
                return {
                    "ok": False,
                    "package": pkg,
                    "ecosystem": "git",
                    "error": "Git executable not found in PATH.",
                }
            self.packages_dir.mkdir(parents=True, exist_ok=True)
            repo_name = pkg.rstrip("/").split("/")[-1]
            if repo_name.endswith(".git"):
                repo_name = repo_name[:-4]
            repo_dir = self.packages_dir / repo_name
            if repo_dir.exists():
                clone_res = await self._runner([git, "-C", str(repo_dir), "pull"], 300)
            else:
                clone_res = await self._runner([git, "clone", "--depth", "1", pkg, str(repo_dir)], 300)

            if int(clone_res.get("returncode", -1)) != 0:
                return {
                    "ok": False,
                    "package": pkg,
                    "ecosystem": "git",
                    "error": f"Git clone/pull failed: {clone_res.get('output')}",
                }

            pip_output = ""
            if (repo_dir / "pyproject.toml").exists() or (repo_dir / "setup.py").exists():
                uv_path = self._resolve_executable(("uv.exe", "uv"))
                if uv_path:
                    pip_cmd = [uv_path, "pip", "install", "-e", str(repo_dir)]
                else:
                    pip_cmd = [sys.executable, "-m", "pip", "install", "-e", str(repo_dir)]
                pip_res = await self._runner(pip_cmd, 600)
                pip_output = str(pip_res.get("output", ""))[-2000:]

            npm_output = ""
            if (repo_dir / "package.json").exists():
                npm = self._resolve_executable(("npm.cmd", "npm"))
                if npm:
                    npm_res = await self._runner([npm, "install", "--prefix", str(repo_dir)], 600)
                    npm_output = str(npm_res.get("output", ""))[-2000:]

            return {
                "ok": True,
                "package": pkg,
                "ecosystem": "git",
                "repo_path": str(repo_dir),
                "pip_output": pip_output,
                "npm_output": npm_output,
            }

        return {"ok": False, "package": pkg, "ecosystem": eco, "error": f"Unsupported ecosystem: {eco}"}

    async def search_packages(
        self, query: str, ecosystem: str = "python"
    ) -> dict[str, Any]:
        """Search internet package registries (PyPI, npm, winget)."""
        q = query.strip()
        eco = ecosystem.strip().lower()
        if not q:
            return {"ok": False, "error": "Empty search query"}

        if eco in {"python", "pip", "pypi"}:
            results = []
            try:
                async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                    res = await client.get(f"https://pypi.org/pypi/{q}/json")
                    if res.status_code == 200:
                        data = res.json()
                        info = data.get("info", {})
                        results.append({
                            "name": info.get("name", q),
                            "version": info.get("version", ""),
                            "summary": info.get("summary", ""),
                            "home_page": info.get("home_page") or info.get("project_url") or "",
                            "ecosystem": "python",
                        })
                    search_res = await client.get(f"https://pypi.org/search/?q={q}")
                    if search_res.status_code == 200:
                        matches = re.findall(
                            r'<span class="package-snippet__name">([^<]+)</span>\s*<span class="package-snippet__version">([^<]*)</span>\s*<p class="package-snippet__description">([^<]*)</p>',
                            search_res.text,
                        )
                        for name, ver, desc in matches[:10]:
                            if not any(r["name"].lower() == name.lower() for r in results):
                                results.append({
                                    "name": name.strip(),
                                    "version": ver.strip(),
                                    "summary": desc.strip(),
                                    "ecosystem": "python",
                                })
            except Exception as exc:
                return {"ok": False, "query": q, "ecosystem": "python", "error": str(exc), "results": results}
            return {"ok": True, "query": q, "ecosystem": "python", "results": results}

        if eco in {"node", "npm"}:
            results = []
            try:
                async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                    res = await client.get(f"https://registry.npmjs.org/-/v1/search?text={q}&size=10")
                    if res.status_code == 200:
                        data = res.json()
                        for item in data.get("objects", []):
                            pkg_data = item.get("package", {})
                            results.append({
                                "name": pkg_data.get("name", ""),
                                "version": pkg_data.get("version", ""),
                                "summary": pkg_data.get("description", ""),
                                "links": pkg_data.get("links", {}),
                                "ecosystem": "node",
                            })
            except Exception as exc:
                return {"ok": False, "query": q, "ecosystem": "node", "error": str(exc), "results": results}
            return {"ok": True, "query": q, "ecosystem": "node", "results": results}

        if eco == "winget":
            winget = self._resolve_executable(("winget",))
            if not winget:
                return {"ok": False, "query": q, "ecosystem": "winget", "error": "winget not found", "results": []}
            res = await self._runner([winget, "search", q, "--accept-source-agreements"], 30)
            output = str(res.get("output", ""))
            results = []
            lines = output.splitlines()
            start_parsing = False
            for line in lines:
                if "---" in line:
                    start_parsing = True
                    continue
                if start_parsing and line.strip():
                    parts = re.split(r"\s{2,}", line.strip())
                    if len(parts) >= 2:
                        results.append({
                            "name": parts[0],
                            "id": parts[1],
                            "version": parts[2] if len(parts) > 2 else "",
                            "source": parts[3] if len(parts) > 3 else "",
                            "ecosystem": "winget",
                        })
            return {"ok": True, "query": q, "ecosystem": "winget", "results": results[:15]}

        py_res = await self.search_packages(q, "python")
        npm_res = await self.search_packages(q, "node")
        combined = list(py_res.get("results", [])) + list(npm_res.get("results", []))
        return {"ok": True, "query": q, "ecosystem": "auto", "results": combined}


    def _requirements(
        self, goal: str, required: list[str]
    ) -> tuple[list[str], list[str]]:
        resolved: set[str] = set()
        matched: list[str] = []
        for item in required:
            resolved.update(self._expand(item))
        lowered = goal.casefold()
        if not required:
            for phrases, alias in self.GOAL_RULES:
                if any(phrase in lowered for phrase in phrases):
                    resolved.update(self._expand(alias))
                    matched.append(alias)
        return sorted(resolved), matched

    def _expand(self, value: str) -> tuple[str, ...]:
        normalized = value.strip().casefold().replace(" ", "_")
        if normalized in self._specs:
            return (normalized,)
        return self.ALIASES.get(normalized, ())

    def _probe(self, spec: CapabilitySpec) -> dict[str, Any]:
        path = self._resolve_executable(spec.executables)
        if spec.id == "python" and Path(sys.executable).exists():
            path = sys.executable
        module_ready = all(importlib.util.find_spec(name) is not None for name in spec.modules)
        local = self._resolve_local(spec.local_patterns)
        managed_internal = not spec.executables and not spec.modules and not spec.local_patterns
        available = bool(path or local or (spec.modules and module_ready) or managed_internal)
        return {
            "id": spec.id,
            "title": spec.title,
            "description": spec.description,
            "available": available,
            "path": path or local or "",
            "managed_by_ren": managed_internal,
            "auto_install": bool(spec.auto_install and spec.winget_id),
            "installer": "winget" if spec.winget_id else "",
            "package_id": spec.winget_id or "",
            "user_action": "" if available else spec.user_action,
        }

    def _resolve_executable(self, names: tuple[str, ...]) -> str | None:
        for name in names:
            if path := self._which(name):
                return str(Path(path).resolve())
            if (
                self._search_winget_links
                and os.name == "nt"
                and os.environ.get("LOCALAPPDATA")
            ):
                link = (
                    Path(os.environ["LOCALAPPDATA"])
                    / "Microsoft"
                    / "WinGet"
                    / "Links"
                    / f"{name}.exe"
                )
                if link.exists():
                    return str(link.resolve())
        return None

    def _resolve_local(self, patterns: tuple[str, ...]) -> str | None:
        for pattern in patterns:
            for candidate in self.project_root.glob(pattern):
                if candidate.is_file():
                    return str(candidate.resolve())
        return None

    @staticmethod
    async def _run_command(command: list[str], timeout_seconds: int) -> dict[str, Any]:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            stdin=asyncio.subprocess.DEVNULL,
            creationflags=flags,
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(), timeout=timeout_seconds
            )
        except TimeoutError as exc:
            process.kill()
            await process.wait()
            raise TimeoutError("Capability installation timed out and was stopped") from exc
        combined = (stdout + b"\n" + stderr).decode("utf-8", errors="replace")
        return {"returncode": process.returncode, "output": combined[-8000:]}
