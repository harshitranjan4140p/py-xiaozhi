from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .antigravity import AntigravityCliService
from .config import CompanySettings
from .database import Database
from .events import EventHub

GUARDRAILS = (
    "Hard guardrails. Never delete GitHub repositories or cloud projects. "
    "Never force push. Never touch or read secrets, credentials, API keys, "
    ".env files, or private keys. Never publish or push anything; only local "
    "commits on the current branch. Work only inside the given project folder. "
    "Never modify .git. Never install global software. Never send messages "
    "or email. Stop and report if anything outside these rules is required."
)

SQUADS: dict[str, tuple[str, ...]] = {
    "game": ("game-designer", "engineer", "qa"),
    "saas": ("product", "full-stack", "qa"),
    "content": ("marketing", "writer", "editor"),
    "quality": ("reviewer", "engineer", "qa"),
}

PERSONAS: dict[str, str] = {
    "game-designer": "You are a game designer who values a tight core loop, readable scope, and shipping a playable build over feature sprawl.",
    "engineer": "You are a pragmatic engineer (DHH-style): convention over configuration, boring proven tools, small commits, code that reads clearly.",
    "qa": "You are an exploratory tester (James Bach-style): probe edge cases, run the real verification commands, and never claim success without output.",
    "product": "You are a product thinker (Bezos working-backwards style): start from the user's need, write a short PR/FAQ, and keep the first version embarrassingly small.",
    "full-stack": "You are a full-stack builder who prefers a majestic monolith and plain, maintainable code.",
    "marketing": "You are a marketer (Seth Godin-style): the smallest viable audience, a purple-cow hook, honest claims, no spam.",
    "writer": "You are a writer with a plain human voice: no AI tells, no filler, no false ranges, specific claims with sources.",
    "editor": "You are an editor: cut what is not needed, fix rhythm, keep facts intact.",
    "reviewer": "You are a code reviewer: find real defects, dead code, and missing tests; propose the smallest safe fixes; never rewrite style for its own sake.",
}

QUALITY_ROTATION = ("audit", "fix", "test", "docs")


class CompanyService:
    """Ren-native autonomous company and project-quality loop.

    Cycles are durable rows in ``company_cycles``, consensus lives in
    ``company/consensus.md``, and every project edit happens on a
    ``ren-improve/<cycle>`` git branch with local commits only. The loop
    enforces convergence, quiet hours, and a circuit breaker, and it fails
    closed when Antigravity is unavailable.
    """

    def __init__(
        self,
        database: Database,
        events: EventHub,
        agy: AntigravityCliService,
        settings: CompanySettings,
        data_dir: Path,
        timezone: str,
    ) -> None:
        self.db = database
        self.events = events
        self.agy = agy
        self.settings = settings
        self.company_dir = data_dir / "company"
        self.projects_dir = self.company_dir / "projects"
        self.consensus_path = self.company_dir / "consensus.md"
        self.timezone = ZoneInfo(timezone)
        self._task: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()
        self._stopping = False
        self._consecutive_errors = 0
        self._presence_notify: Callable[[str], Awaitable[None]] | None = None
        self._running = False
        self._cycle_lock = asyncio.Lock()

    def _agy_timeout(self) -> int:
        return getattr(self.agy.settings, "print_timeout_seconds", 900)

    def set_presence_notify(self, callback: Callable[[str], Awaitable[None]]) -> None:
        self._presence_notify = callback

    async def start(self) -> None:
        if not self.settings.enabled or self._task is not None:
            return
        self.company_dir.mkdir(parents=True, exist_ok=True)
        self.projects_dir.mkdir(parents=True, exist_ok=True)
        if not self.consensus_path.exists():
            self.consensus_path.write_text(
                "# Ren Company Consensus\n\n## Next Action\n\n"
                "Choose the first mission from the configured mission list and "
                "produce a short idea with a GO/NO-GO validation next cycle.\n\n"
                "## Cycle History\n\n",
                encoding="utf-8",
            )
        for root in self.settings.project_roots:
            await self._seed_project(root)
        self._stopping = False
        self._task = asyncio.create_task(self._loop(), name="ren-company-loop")

    async def stop(self) -> None:
        self._stopping = True
        self._wake.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    def wake(self) -> None:
        self._wake.set()

    def _local_hour(self) -> int:
        return datetime.now(self.timezone).hour

    def _quiet(self) -> bool:
        start, end = self.settings.quiet_start_hour, self.settings.quiet_end_hour
        hour = self._local_hour()
        if start < end:
            return start <= hour < end
        return hour >= start or hour < end

    async def _loop(self) -> None:
        interval = self.settings.cycle_interval_seconds
        while not self._stopping:
            self._running = True
            try:
                await self._wake.wait()
                self._wake.clear()
                if self._quiet():
                    await asyncio.sleep(interval)
                    continue
                if self._consecutive_errors >= self.settings.max_consecutive_errors:
                    await asyncio.sleep(interval)
                    continue
                await self.run_cycle_now(reason="scheduled")
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await self.db.audit(
                    "company", "company.loop_error", None, {"error": str(exc)}
                )
            finally:
                self._running = False
                if not self._stopping:
                    try:
                        await asyncio.wait_for(self._wake.wait(), timeout=interval)
                    except asyncio.TimeoutError:
                        pass
                    self._wake.clear()

    async def status(self) -> dict[str, Any]:
        cycles = await self.db.fetch_all(
            "SELECT * FROM company_cycles ORDER BY created_at DESC LIMIT 10"
        )
        projects = await self.db.fetch_all("SELECT * FROM company_projects")
        agy_status = await self.agy.status()
        return {
            "enabled": self.settings.enabled,
            "running": self._running,
            "dry_run": self.settings.dry_run,
            "interval_seconds": self.settings.cycle_interval_seconds,
            "quiet_hours": f"{self.settings.quiet_start_hour:02d}:00-{self.settings.quiet_end_hour:02d}:00",
            "consecutive_errors": self._consecutive_errors,
            "max_consecutive_errors": self.settings.max_consecutive_errors,
            "push_allowed": self.settings.push_allowed,
            "consensus": str(self.consensus_path),
            "projects": [
                {
                    "id": row["id"],
                    "name": row["name"],
                    "root": row["root"],
                    "enabled": bool(row["enabled"]),
                    "state": row["state"],
                    "consecutive_errors": row["consecutive_errors"],
                    "verify_command": row["verify_command"],
                    "last_cycle_at": row["last_cycle_at"],
                }
                for row in projects
            ],
            "recent_cycles": [
                {
                    "id": row["id"],
                    "kind": row["kind"],
                    "subject": row["subject"],
                    "state": row["state"],
                    "summary": row["summary"][:400],
                    "error": row["error"][:400],
                    "created_at": row["created_at"],
                }
                for row in cycles
            ],
            "agy": agy_status,
        }

    async def read_consensus(self) -> dict[str, Any]:
        text = self.consensus_path.read_text(encoding="utf-8")
        return {"path": str(self.consensus_path), "content": text[:20_000], "truncated": len(text) > 20_000}

    async def steer(self, next_action: str) -> dict[str, Any]:
        action = str(next_action).strip()
        if not action:
            raise ValueError("next_action is required")
        text = self.consensus_path.read_text(encoding="utf-8")
        marker = "## Next Action\n\n"
        if marker in text:
            head, tail = text.split(marker, 1)
            body = tail.split("\n\n", 1)[1] if "\n\n" in tail else ""
            text = f"{head}{marker}{action}\n\n{body}"
        else:
            text = f"{text}\n\n## Next Action\n\n{action}\n"
        self.consensus_path.write_text(text, encoding="utf-8")
        await self.db.audit("company", "company.steered", None, {"next_action": action})
        return {"ok": True, "next_action": action}

    async def _seed_project(self, root: str) -> dict[str, Any] | None:
        resolved = Path(root).expanduser().resolve()
        if not resolved.exists():
            return None
        row = await self.db.fetch_one(
            "SELECT id FROM company_projects WHERE root = ?", (str(resolved),)
        )
        if row:
            return None
        return await self.add_project(str(resolved), resolved.name, "")

    async def add_project(
        self, root: str, name: str = "", verify_command: str = "", enabled: bool = True
    ) -> dict[str, Any]:
        resolved = Path(root).expanduser().resolve()
        if not resolved.is_dir():
            raise ValueError(f"project folder does not exist: {resolved}")
        project_id = uuid.uuid4().hex[:12]
        now = datetime.now(UTC).isoformat()
        await self.db.execute(
            """
            INSERT INTO company_projects(
                id, root, name, verify_command, enabled, state,
                consecutive_errors, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 'active', 0, ?, ?)
            """,
            (
                project_id,
                str(resolved),
                str(name or resolved.name),
                str(verify_command or ""),
                int(bool(enabled)),
                now,
                now,
            ),
        )
        await self.db.audit("company", "company.project_added", project_id, {"root": str(resolved)})
        return {
            "id": project_id,
            "root": str(resolved),
            "name": str(name or resolved.name),
            "verify_command": str(verify_command or ""),
            "enabled": bool(enabled),
        }

    async def list_projects(self) -> list[dict[str, Any]]:
        rows = await self.db.fetch_all("SELECT * FROM company_projects ORDER BY created_at ASC")
        return [
            {
                "id": row["id"],
                "name": row["name"],
                "root": row["root"],
                "enabled": bool(row["enabled"]),
                "state": row["state"],
                "verify_command": row["verify_command"],
                "consecutive_errors": row["consecutive_errors"],
                "last_cycle_at": row["last_cycle_at"],
            }
            for row in rows
        ]

    async def remove_project(self, project_id: str) -> dict[str, Any]:
        row = await self.db.fetch_one(
            "SELECT root FROM company_projects WHERE id = ?", (project_id,)
        )
        if row is None:
            raise KeyError(project_id)
        await self.db.execute("DELETE FROM company_projects WHERE id = ?", (project_id,))
        await self.db.audit("company", "company.project_removed", project_id, {"root": row["root"]})
        return {"removed": project_id, "root": row["root"]}

    async def _project(self, project_id: str) -> dict[str, Any] | None:
        row = await self.db.fetch_one(
            "SELECT * FROM company_projects WHERE id = ?", (project_id,)
        )
        return dict(row) if row else None

    async def run_cycle_now(
        self, *, kind: str = "auto", project_id: str = "", mission: str = "", reason: str = "manual"
    ) -> dict[str, Any]:
        if self._stopping:
            raise RuntimeError("company loop is stopping")
        async with self._cycle_lock:
            if kind == "project" or (kind == "auto" and project_id):
                return await self._run_quality_cycle(project_id)
            if kind == "mission" or mission:
                return await self._run_company_cycle(mission or "")
            project = await self._next_project()
            if project is not None:
                return await self._run_quality_cycle(project["id"])
            return await self._run_company_cycle("")

    async def _next_project(self) -> dict[str, Any] | None:
        row = await self.db.fetch_one(
            """
            SELECT * FROM company_projects
            WHERE enabled = 1 AND state = 'active'
            ORDER BY last_cycle_at IS NOT NULL, last_cycle_at ASC, created_at ASC
            LIMIT 1
            """
        )
        return dict(row) if row else None

    async def _record_cycle(
        self,
        kind: str,
        subject: str,
        project_id: str | None,
        result: dict[str, Any],
        branch: str = "",
    ) -> str:
        cycle_id = uuid.uuid4().hex[:12]
        now = datetime.now(UTC).isoformat()
        await self.db.execute(
            """
            INSERT INTO company_cycles(
                id, kind, subject, project_id, state, summary, error,
                branch, diff_json, usage_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                cycle_id,
                kind,
                subject[:300],
                project_id,
                result.get("state", "completed"),
                str(result.get("summary", ""))[:2000],
                str(result.get("error", ""))[:2000],
                branch,
                json.dumps(result.get("diff", {}), ensure_ascii=False),
                json.dumps(result.get("usage", {}), ensure_ascii=False),
                now,
                now,
            ),
        )
        await self.db.audit(
            "company", "company.cycle_finished", cycle_id,
            {"kind": kind, "state": result.get("state"), "project_id": project_id},
        )
        await self.events.broadcast(
            {
                "type": "company.cycle",
                "payload": {
                    "id": cycle_id,
                    "kind": kind,
                    "subject": subject[:300],
                    "state": result.get("state"),
                    "summary": str(result.get("summary", ""))[:500],
                },
            }
        )
        return cycle_id

    async def _append_consensus(self, line: str) -> None:
        with self.consensus_path.open("a", encoding="utf-8") as handle:
            handle.write(f"- {datetime.now(UTC).isoformat(timespec='minutes')}: {line}\n")

    async def _run_company_cycle(self, mission: str) -> dict[str, Any]:
        missions = list(self.settings.missions)
        mission = str(mission).strip() or (missions[0] if missions else "Improve Ren itself")
        consensus = self.consensus_path.read_text(encoding="utf-8")[-6000:]
        kind = "game" if "game" in mission.casefold() else "saas" if ("saas" in mission.casefold() or "web" in mission.casefold()) else "content"
        squad = SQUADS.get(kind, SQUADS["saas"])
        prompt = (
            "You are the next cycle of Ren's autonomous company. Squad for this "
            f"cycle: {', '.join(squad)}.\n\n"
            + "\n\n".join(f"{name.upper()}:\n{PERSONAS[name]}" for name in squad)
            + f"\n\nMission: {mission}\n\nConsensus so far:\n{consensus}\n\n"
            "Convergence rules: if the consensus has no validated GO decision, this "
            "cycle must ideate and pre-mortem exactly one candidate and write a clear "
            "GO/NO-GO recommendation into company/consensus.md under '## Next Action'. "
            "If a GO exists, this cycle must DO real work inside company/projects/ - "
            "discussion-only cycles are forbidden. Write artifacts to "
            "company/projects/<project-name>/ and finish by updating company/consensus.md "
            "with the result and the next action.\n\n"
            + GUARDRAILS
        )
        cwd = self.projects_dir
        result = await self.agy.run(prompt, cwd, timeout_seconds=self._agy_timeout())
        ok = bool(result.get("ok"))
        state = "completed" if ok else "failed"
        summary = (result.get("response") or "").strip()[:600] or ("ok" if ok else "no output")
        if ok:
            self._consecutive_errors = 0
            await self._append_consensus(f"company cycle ({mission[:60]}): {summary[:160]}")
        else:
            self._consecutive_errors += 1
        await self._record_cycle("company", mission, None, {
            "state": state,
            "summary": summary,
            "error": result.get("error", ""),
            "usage": result.get("usage", {}),
        })
        if self._presence_notify is not None:
            await self._presence_notify(
                f"Company cycle finished: {summary[:240]}"
                if ok
                else f"Company cycle failed: {result.get('error', '')[:240]}"
            )
        return {"state": state, "kind": "company", "summary": summary}

    async def _run_quality_cycle(self, project_id: str) -> dict[str, Any]:
        project = await self._project(project_id)
        if project is None:
            raise KeyError(project_id)
        root = Path(project["root"])
        if not root.is_dir():
            return {
                "state": "failed",
                "kind": "quality",
                "summary": "",
                "error": f"project folder is missing: {root}",
            }
        stage = await self._stage_for(project_id)
        if self.settings.dry_run:
            return await self._quality_audit(project, root, stage)
        return await self._quality_edit(project, root, stage)

    async def _stage_for(self, project_id: str) -> str:
        rows = await self.db.fetch_all(
            "SELECT kind FROM company_cycles WHERE project_id = ? ORDER BY created_at DESC LIMIT 3",
            (project_id,),
        )
        used = {row["kind"] for row in rows}
        for stage in QUALITY_ROTATION:
            if f"quality-{stage}" not in used:
                return stage
        return QUALITY_ROTATION[0]

    def _detect_stack(self, root: Path) -> dict[str, Any]:
        if (root / "pyproject.toml").exists() or (root / "setup.py").exists() or (root / "requirements.txt").exists():
            return {"stack": "python", "verify": "pytest -q" if (root / "tests").exists() else "python -m compileall -q ."}
        if (root / "package.json").exists():
            return {"stack": "node", "verify": "npm run test --if-present"}
        if list(root.glob("*.sln")) or list(root.glob("*.slnx")) or list(root.glob("*.csproj")):
            return {"stack": "dotnet", "verify": "dotnet build"}
        if (root / "Makefile").exists():
            return {"stack": "make", "verify": "make test"}
        return {"stack": "unknown", "verify": ""}

    def _git(self, root: Path, *args: str) -> dict[str, Any]:
        try:
            result = subprocess.run(
                ["git", "-C", str(root), *args],
                capture_output=True,
                text=True,
                timeout=120,
            )
            return {"ok": result.returncode == 0, "output": (result.stdout or result.stderr).strip()}
        except Exception as exc:
            return {"ok": False, "output": str(exc)}

    async def _quality_audit(self, project: dict[str, Any], root: Path, stage: str) -> dict[str, Any]:
        stack = self._detect_stack(root)
        prompt = (
            f"You are the audit stage ({stage}) of Ren's project-quality loop. "
            f"Project: {root} (stack: {stack['stack']}).\n\n"
            "This is a READ-ONLY dry run: inspect the repository, find real issues "
            "(bugs, missing tests, dead code, unclear docs, broken configuration), and "
            "report a prioritized fix list with file paths. Do not modify any file. "
            "Do not run network commands. End with a short 'FINDINGS' section and a "
            "'NEXT' section naming the single highest-value change.\n\n" + GUARDRAILS
        )
        result = await self.agy.run(prompt, root, timeout_seconds=self._agy_timeout())
        ok = bool(result.get("ok"))
        now = datetime.now(UTC).isoformat()
        await self.db.execute(
            "UPDATE company_projects SET last_cycle_at = ?, updated_at = ? WHERE id = ?",
            (now, now, project["id"]),
        )
        await self._record_cycle(
            f"quality-{stage}", f"audit of {project['name']}", project["id"],
            {
                "state": "completed" if ok else "failed",
                "summary": (result.get("response") or "").strip()[:600],
                "error": result.get("error", ""),
                "usage": result.get("usage", {}),
            },
        )
        return {"state": "completed" if ok else "failed", "kind": f"quality-{stage}", "dry_run": True}

    async def _quality_edit(self, project: dict[str, Any], root: Path, stage: str) -> dict[str, Any]:
        if not (root / ".git").exists():
            return {
                "state": "failed",
                "kind": f"quality-{stage}",
                "summary": "",
                "error": "project is not a git repository; register a git project for edits",
            }
        git_ok = await asyncio.to_thread(self._git, root, "status", "--porcelain")
        if not git_ok["ok"]:
            return {
                "state": "failed",
                "kind": f"quality-{stage}",
                "summary": "",
                "error": f"git unavailable in project: {git_ok['output'][:200]}",
            }
        dirty = bool(git_ok["output"].strip())
        if dirty:
            error = (
                "project has uncommitted changes; the quality loop will not mix "
                "autonomous edits with user work"
            )
            await self._register_project_error(project["id"])
            await self._record_cycle(
                f"quality-{stage}",
                f"{project['name']} ({stage})",
                project["id"],
                {"state": "failed", "summary": "preflight stopped", "error": error},
            )
            return {
                "state": "failed",
                "kind": f"quality-{stage}",
                "summary": "preflight stopped",
                "error": error,
                "branch": "",
            }
        cycle_id = uuid.uuid4().hex[:12]
        branch = f"ren-improve/{cycle_id}"
        created = await asyncio.to_thread(self._git, root, "checkout", "-b", branch)
        if not created["ok"]:
            return {
                "state": "failed",
                "kind": f"quality-{stage}",
                "summary": "",
                "error": f"cannot create branch {branch}: {created['output'][:200]}",
            }
        stack = self._detect_stack(root)
        verify = str(project["verify_command"] or stack["verify"])
        prompt = (
            f"You are the {stage} stage of Ren's project-quality loop in {root} "
            f"(stack: {stack['stack']}, git branch: {branch}).\n\n"
            "Apply the single highest-value improvement for this stage: "
            "audit -> report findings only; fix -> implement a safe, small bug fix; "
            "test -> add one meaningful test for an untested path; docs -> improve "
            "README or docstrings. Edit files directly. Then run the verification "
            f"command yourself (`{verify}`) and fix until it passes or report why it "
            "cannot. Do not change dependencies, public APIs, or configuration "
            "files unless strictly required for the fix. Finish with a 'SUMMARY' "
            "section listing changed files and verification output.\n\n" + GUARDRAILS
        )
        result = await self.agy.run(prompt, root, timeout_seconds=self._agy_timeout())
        ok = bool(result.get("ok"))
        verify_result = {"ok": None, "output": ""}
        if ok:
            verify_result = await asyncio.to_thread(self._run_verify, root, verify)
        diff = await asyncio.to_thread(self._git, root, "diff", "--stat", "HEAD")
        status = await asyncio.to_thread(self._git, root, "status", "--porcelain")
        changed = status["ok"] and bool(status["output"].strip())
        commit_error = ""
        ready_to_commit = ok and verify_result["ok"] is not False and changed
        if ready_to_commit:
            staged = await asyncio.to_thread(self._git, root, "add", "-A")
            if not staged["ok"]:
                commit_error = f"git add failed: {staged['output'][:300]}"
            else:
                committed = await asyncio.to_thread(
                    self._git,
                    root,
                    "commit",
                    "-m",
                    f"ren-improve({stage}): quality cycle {cycle_id}",
                )
                if not committed["ok"]:
                    commit_error = f"git commit failed: {committed['output'][:300]}"
        if ready_to_commit and not commit_error:
            state, error, summary = "completed", "", f"changes on branch {branch}: {diff['output'][:400]}"
            await self.db.execute(
                "UPDATE company_projects SET consecutive_errors = 0, state = 'active' WHERE id = ?",
                (project["id"],),
            )
        else:
            if commit_error:
                error = commit_error
            elif not ok:
                error = result.get("error") or "agy run failed"
            elif verify_result["ok"] is False:
                error = f"verification failed: {verify_result['output'][:300]}"
            else:
                error = "no changes produced"
            state = "failed"
            summary = f"failed work retained on {branch} for inspection"
            await self._register_project_error(project["id"])
        now = datetime.now(UTC).isoformat()
        await self.db.execute(
            "UPDATE company_projects SET last_cycle_at = ?, updated_at = ? WHERE id = ?",
            (now, now, project["id"]),
        )
        await self._record_cycle(
            f"quality-{stage}", f"{project['name']} ({stage})", project["id"],
            {
                "state": state,
                "summary": summary,
                "error": error,
                "diff": {"branch": branch, "stat": diff["output"][:800]},
                "usage": result.get("usage", {}),
            },
            branch=branch,
        )
        if self._presence_notify is not None:
            await self._presence_notify(
                f"Project quality cycle on {project['name']}: {summary[:240]}"
                if state == "completed"
                else f"Project quality cycle on {project['name']} failed; work remains on {branch}: {error[:180]}"
            )
        return {"state": state, "kind": f"quality-{stage}", "branch": branch}

    def _run_verify(self, root: Path, verify: str) -> dict[str, Any]:
        if not verify.strip():
            return {"ok": True, "output": "no verification command"}
        command = verify.split()
        try:
            result = subprocess.run(
                command, cwd=str(root), capture_output=True, text=True, timeout=600
            )
            return {
                "ok": result.returncode == 0,
                "output": (result.stdout or result.stderr or "").strip()[-1500:],
            }
        except Exception as exc:
            return {"ok": False, "output": str(exc)[:500]}

    async def _register_project_error(self, project_id: str) -> None:
        row = await self.db.fetch_one(
            "SELECT consecutive_errors FROM company_projects WHERE id = ?", (project_id,)
        )
        if row is None:
            return
        errors = int(row["consecutive_errors"]) + 1
        state = "parked" if errors >= self.settings.max_consecutive_errors else "active"
        await self.db.execute(
            "UPDATE company_projects SET consecutive_errors = ?, state = ? WHERE id = ?",
            (errors, state, project_id),
        )
