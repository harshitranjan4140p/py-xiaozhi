from __future__ import annotations

import asyncio
import importlib.util
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable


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
