from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from ren_core.antigravity import AntigravityCliService
from ren_core.autocompany import CompanyService
from ren_core.config import AntigravitySettings, CompanySettings
from ren_core.database import Database
from ren_core.events import EventHub


def _write_fake_agy(tmp_path: Path) -> str:
    script = tmp_path / "fake_agy.py"
    script.write_text(
        """
import json, sys, uuid
from pathlib import Path

args = sys.argv[1:]
if "--version" in args:
    print("0.0.0-fake")
    raise SystemExit(0)

prompt = ""
if "-p" in args:
    prompt = args[args.index("-p") + 1]

cwd = Path.cwd()
if "reply with the single word pong" in prompt:
    print(json.dumps({"status": "SUCCESS", "response": "pong", "usage": {}}))
elif "ren-improve" in prompt:
    target = cwd / "ren-agent-fix.txt"
    target.write_text(f"fixed {uuid.uuid4()}\\n", encoding="utf-8")
    print(json.dumps({"status": "SUCCESS", "response": "SUMMARY: changed ren-agent-fix.txt", "usage": {}}))
elif "FINDINGS" in prompt:
    print(json.dumps({"status": "SUCCESS", "response": "FINDINGS: one dead import. NEXT: remove it.", "usage": {}}))
elif "GO/NO-GO" in prompt:
    print(json.dumps({"status": "SUCCESS", "response": "GO: build a tiny game.", "usage": {}}))
else:
    print(json.dumps({"status": "SUCCESS", "response": "done", "usage": {}}))
""".strip(),
        encoding="utf-8",
    )
    launcher = tmp_path / "agy.cmd"
    launcher.write_text(
        f'@echo off\r\n"{sys.executable}" "{script}" %*\r\n', encoding="utf-8"
    )
    return str(launcher)


def _ensure_git_on_path(monkeypatch: pytest.MonkeyPatch) -> None:
    candidate = Path("D:/Ren Ai/.tools/git/cmd")
    if candidate.is_dir():
        monkeypatch.setenv("PATH", f"{candidate};{os.environ.get('PATH', '')}")


def _git_repo(root: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "ren@test"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "ren-test"], cwd=root, check=True)
    (root / "main.txt").write_text("hello\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "commit", "-qm", "initial"], cwd=root, check=True)


@pytest.mark.asyncio
async def test_project_registry_crud(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    agy = AntigravityCliService(AntigravitySettings(executable=_write_fake_agy(tmp_path)))
    company = CompanyService(
        database, EventHub(), agy, CompanySettings(enabled=True), tmp_path, "Asia/Kolkata"
    )
    project = await company.add_project(str(tmp_path), "pilot", verify_command="cmd /c exit 0")
    projects = await company.list_projects()
    assert projects[0]["name"] == "pilot"
    await company.remove_project(project["id"])
    assert await company.list_projects() == []
    await company.stop()


@pytest.mark.asyncio
async def test_steer_and_consensus(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    agy = AntigravityCliService(AntigravitySettings(executable=_write_fake_agy(tmp_path)))
    company = CompanyService(
        database, EventHub(), agy, CompanySettings(enabled=True), tmp_path, "Asia/Kolkata"
    )
    await company.start()
    try:
        await company.steer("Fix the login bug")
        consensus = await company.read_consensus()
        assert "Fix the login bug" in consensus["content"]
    finally:
        await company.stop()


@pytest.mark.asyncio
async def test_dry_run_audit_is_read_only(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    project_root = tmp_path / "app"
    project_root.mkdir()
    (project_root / "main.py").write_text("print('x')\n", encoding="utf-8")
    agy = AntigravityCliService(AntigravitySettings(executable=_write_fake_agy(tmp_path)))
    company = CompanyService(
        database,
        EventHub(),
        agy,
        CompanySettings(enabled=True, dry_run=True),
        tmp_path,
        "Asia/Kolkata",
    )
    await company.start()
    try:
        project = await company.add_project(str(project_root))
        result = await company.run_cycle_now(kind="project", project_id=project["id"])
        assert result["state"] == "completed"
        assert result.get("dry_run") is True
        assert (project_root / "ren-agent-fix.txt").exists() is False
        rows = await database.fetch_all("SELECT * FROM company_cycles")
        assert len(rows) == 1
        assert rows[0]["kind"].startswith("quality-")
    finally:
        await company.stop()


@pytest.mark.asyncio
async def test_quality_edit_commits_success_and_retains_failure_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ensure_git_on_path(monkeypatch)
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    project_root = tmp_path / "app"
    project_root.mkdir()
    _git_repo(project_root)
    agy = AntigravityCliService(AntigravitySettings(executable=_write_fake_agy(tmp_path)))
    settings = CompanySettings(
        enabled=True, dry_run=False, max_consecutive_errors=3
    )
    company = CompanyService(database, EventHub(), agy, settings, tmp_path, "Asia/Kolkata")
    await company.start()
    try:
        project = await company.add_project(str(project_root), "app", verify_command="cmd /c exit 0")
        result = await company.run_cycle_now(kind="project", project_id=project["id"])
        assert result["state"] == "completed", result
        assert result["branch"].startswith("ren-improve/")
        assert (project_root / "ren-agent-fix.txt").exists()
        branches = subprocess.run(
            ["git", "branch"], cwd=project_root, capture_output=True, text=True
        ).stdout
        assert result["branch"] in branches

        broken_root = tmp_path / "broken"
        broken_root.mkdir()
        _git_repo(broken_root)
        failing = await company.add_project(
            str(broken_root), "broken", verify_command="cmd /c exit 1"
        )
        failed = await company.run_cycle_now(kind="project", project_id=failing["id"])
        assert failed["state"] == "failed"
        assert failed["branch"].startswith("ren-improve/")
        row = await company._project(failing["id"])
        assert row is not None and row["consecutive_errors"] == 1
    finally:
        await company.stop()


@pytest.mark.asyncio
async def test_quality_edit_refuses_a_dirty_user_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ensure_git_on_path(monkeypatch)
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    project_root = tmp_path / "dirty-app"
    project_root.mkdir()
    _git_repo(project_root)
    user_file = project_root / "main.txt"
    user_file.write_text("user work in progress\n", encoding="utf-8")
    agy = AntigravityCliService(
        AntigravitySettings(executable=_write_fake_agy(tmp_path))
    )
    company = CompanyService(
        database,
        EventHub(),
        agy,
        CompanySettings(enabled=True, dry_run=False),
        tmp_path,
        "Asia/Kolkata",
    )
    await company.start()
    try:
        project = await company.add_project(str(project_root), "dirty-app")
        result = await company.run_cycle_now(kind="project", project_id=project["id"])

        assert result["state"] == "failed"
        assert "uncommitted changes" in result["error"]
        assert result["branch"] == ""
        assert user_file.read_text(encoding="utf-8") == "user work in progress\n"
        assert not (project_root / "ren-agent-fix.txt").exists()
    finally:
        await company.stop()


@pytest.mark.asyncio
async def test_company_mission_cycle_appends_consensus(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    agy = AntigravityCliService(AntigravitySettings(executable=_write_fake_agy(tmp_path)))
    company = CompanyService(
        database,
        EventHub(),
        agy,
        CompanySettings(enabled=True, missions=("GO/NO-GO: build a game",)),
        tmp_path,
        "Asia/Kolkata",
    )
    await company.start()
    try:
        result = await company.run_cycle_now(kind="mission", mission="GO/NO-GO: build a game")
        assert result["state"] == "completed"
        consensus = await company.read_consensus()
        assert "company cycle" in consensus["content"]
    finally:
        await company.stop()
