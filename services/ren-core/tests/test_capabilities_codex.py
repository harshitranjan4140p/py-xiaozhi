from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from ren_core.capabilities import CapabilityService
from ren_core.codex_cli import CodexCliService
from ren_core.config import PermissionSettings
from ren_core.models import AgentRole, PermissionClass
from ren_core.permissions import PermissionEngine


@pytest.mark.asyncio
async def test_capability_assessment_expands_self_edit_dependencies(
    tmp_path: Path,
) -> None:
    paths = {
        "codex.cmd": "C:/tools/codex.cmd",
        "git": "C:/tools/git.exe",
        "dotnet": "C:/tools/dotnet.exe",
    }
    service = CapabilityService(
        tmp_path, executable_lookup=lambda name: paths.get(name)
    )

    result = await service.assess("Please improve your own code safely")

    assert result["requirements"] == ["codex", "dotnet", "git", "python"]
    assert result["can_execute_now"] is True
    assert result["unknown_requirements"] == []


@pytest.mark.asyncio
async def test_capability_ensure_uses_only_curated_package_id(tmp_path: Path) -> None:
    paths = {"winget": "C:/tools/winget.exe"}
    commands: list[list[str]] = []

    async def runner(command: list[str], timeout: int) -> dict[str, Any]:
        commands.append(command)
        paths["ffmpeg"] = "C:/tools/ffmpeg.exe"
        return {"returncode": 0, "output": "installed"}

    service = CapabilityService(
        tmp_path,
        executable_lookup=lambda name: paths.get(name),
        runner=runner,
    )

    result = await service.ensure("Convert this video", ["video"])

    assert result["ok"] is True
    assert commands
    assert "Gyan.FFmpeg" in commands[0]
    assert result["after"]["can_execute_now"] is True


def test_codex_runs_remain_read_only_despite_run_name_prefix() -> None:
    engine = PermissionEngine(PermissionSettings(full_control=False))

    assert engine.classify("ren.codex.runs") is PermissionClass.READ
    assert engine.classify("ren.codex.run") is PermissionClass.EXTERNAL
    assert engine.classify("ren.codex.self_edit") is PermissionClass.EXTERNAL
    assert engine.evaluate(AgentRole.OPERATOR, "ren.codex.runs", {}).allowed is True


@pytest.mark.asyncio
@pytest.mark.skipif(not shutil.which("git"), reason="git executable not found")
async def test_self_edit_preserves_dirty_user_change_and_can_rollback(
    tmp_path: Path,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    subprocess.run(["git", "init"], cwd=project, check=True, capture_output=True)
    target = project / "ren.txt"
    target.write_text("base\n", encoding="utf-8")
    subprocess.run(["git", "add", "ren.txt"], cwd=project, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@localhost",
            "commit",
            "-m",
            "baseline",
        ],
        cwd=project,
        check=True,
        capture_output=True,
    )
    target.write_text("base\nuser change\n", encoding="utf-8")
    service = CodexCliService(project, tmp_path / "data" / "workspace")
    service.executable = lambda: "codex.cmd"  # type: ignore[method-assign]

    async def fake_execute(
        executable: str,
        prompt: str,
        workdir: Path,
        timeout_seconds: int,
    ) -> dict[str, Any]:
        candidate = workdir / "ren.txt"
        candidate.write_text(
            candidate.read_text(encoding="utf-8") + "codex change\n",
            encoding="utf-8",
        )
        return {"ok": True, "final_message": "done"}

    service._execute = fake_execute  # type: ignore[method-assign]

    result = await service.self_edit("Add one safe line", validation="none")

    assert result["ok"] is True
    assert target.read_text(encoding="utf-8") == "base\nuser change\ncodex change\n"
    rollback = await service.rollback(result["run_id"])
    assert rollback["ok"] is True
    assert target.read_text(encoding="utf-8") == "base\nuser change\n"
