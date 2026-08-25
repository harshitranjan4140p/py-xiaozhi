from __future__ import annotations

import asyncio
import base64
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable
from zoneinfo import ZoneInfo

import httpx

from .events import EventHub
from .browser import BrowserController
from .jobs import JobDirector
from .memory import MemoryStore
from .models import (
    AgentRole,
    ApprovalRequest,
    JobCreate,
    JobState,
    MemoryCreate,
    MemoryKind,
    MemoryTier,
    OverlayCommand,
    PermissionClass,
)
from .permissions import PermissionEngine
from .preferences import PreferenceStore
from .research import WebResearchService
from .timers import TimerService
from .models import TimerCreate
from .workspace import WorkspaceService


ToolHandler = Callable[[AgentRole, dict[str, Any]], Awaitable[dict[str, Any]]]


def _tool(name: str, description: str, properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties,
            "required": required or [],
            "additionalProperties": False,
        },
    }


def _result(payload: Any, *, error: bool = False) -> dict[str, Any]:
    import json

    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    return {"content": [{"type": "text", "text": text}], "isError": error}


class RenToolRouter:
    USER_BROWSER_PROCESSES = {
        "msedge.exe",
        "chrome.exe",
        "firefox.exe",
        "brave.exe",
        "opera.exe",
        "vivaldi.exe",
    }

    def __init__(
        self,
        jobs: JobDirector,
        memory: MemoryStore,
        timers: TimerService,
        events: EventHub,
        permissions: PermissionEngine,
        browser_profile_dir: Path,
        workspace_root: Path | None = None,
        preferences: PreferenceStore | None = None,
    ) -> None:
        self.jobs = jobs
        self.memory = memory
        self.timers = timers
        self.events = events
        self.permissions = permissions
        self.preferences = preferences
        self.browser = BrowserController(browser_profile_dir)
        self.research = WebResearchService()
        self.workspace = WorkspaceService(
            workspace_root or browser_profile_dir.parent / "workspace"
        )
        self._vision: dict[AgentRole, dict[str, str]] = {}
        self._handlers: dict[str, ToolHandler] = {
            "ren.context.query": self._context_query,
            "ren.preferences.status": self._preferences_status,
            "ren.memory.context": self._memory_context,
            "ren.memory.propose": self._memory_propose,
            "ren.memory.history": self._memory_history,
            "ren.memory.restore": self._memory_restore,
            "ren.memory.feedback": self._memory_feedback,
            "ren.memory.profile": self._memory_profile,
            "ren.memory.timeline": self._memory_timeline,
            "ren.memory.statistics": self._memory_statistics,
            "ren.memory.promote": self._memory_promote,
            "ren.memory.consolidate": self._memory_consolidate,
            "ren.memory.forget": self._memory_forget,
            "ren.tools.catalog": self._tools_catalog,
            "ren.time.now": self._time_now,
            "ren.timer.set": self._timer_set,
            "ren.timer.list": self._timer_list,
            "ren.timer.cancel": self._timer_cancel,
            "ren.jobs.delegate": self._jobs_delegate,
            "ren.jobs.status": self._jobs_status,
            "ren.jobs.latest": self._jobs_latest,
            "ren.jobs.cancel": self._jobs_cancel,
            "ren.jobs.claim": self._jobs_claim,
            "ren.jobs.context": self._jobs_context,
            "ren.jobs.progress": self._jobs_progress,
            "ren.jobs.request_approval": self._jobs_request_approval,
            "ren.jobs.complete": self._jobs_complete,
            "ren.jobs.fail": self._jobs_fail,
            "ren.overlay.show": self._overlay_show,
            "ren.overlay.clear": self._overlay_clear,
            "ren.avatar.move": self._avatar_action,
            "ren.avatar.point": self._avatar_action,
            "ren.avatar.look": self._avatar_action,
            "ren.avatar.act": self._avatar_action,
            "ren.avatar.reset": self._avatar_action,
            "ren.avatar.hide": self._avatar_action,
            "ren.avatar.return": self._avatar_action,
            "ren.avatar.bubble": self._avatar_action,
            "ren.screen.context": self._screen_context,
            "ren.screen.inspect": self._screen_inspect,
            "ren.screen.analyze": self._screen_analyze,
            "ren.apps.open": self._shell_action,
            "ren.input.click": self._shell_action,
            "ren.input.type": self._shell_action,
            "ren.input.move": self._shell_action,
            "ren.input.click_at": self._shell_action,
            "ren.input.scroll": self._shell_action,
            "ren.input.hotkey": self._shell_action,
            "ren.system.specs": self._shell_action,
            "ren.system.performance": self._shell_action,
            "ren.system.processes": self._shell_action,
            "ren.clipboard.read": self._shell_action,
            "ren.clipboard.write": self._shell_action,
            "ren.notification.show": self._shell_action,
            "ren.workspace.status": self._workspace_status,
            "ren.workspace.list": self._workspace_list,
            "ren.workspace.read": self._workspace_read,
            "ren.workspace.write": self._workspace_write,
            "ren.workspace.search": self._workspace_search,
            "ren.workspace.present": self._workspace_present,
            "ren.sandbox.status": self._sandbox_status,
            "ren.sandbox.run": self._sandbox_run,
            "ren.browser.navigate": self._browser_navigate,
            "ren.browser.snapshot": self._browser_snapshot,
            "ren.browser.click": self._browser_mutation,
            "ren.browser.type": self._browser_mutation,
            "ren.browser.back": self._browser_mutation,
            "ren.web.search": self._web_search,
            "ren.web.extract": self._web_extract,
            "ren.research.collect": self._research_collect,
        }
        self._schemas = self._build_schemas()

    async def configure_capabilities(
        self, role: AgentRole, capabilities: dict[str, Any]
    ) -> None:
        vision = capabilities.get("vision") or {}
        if isinstance(vision, dict) and vision.get("url"):
            identity = capabilities.get("_ren_identity") or {}
            self._vision[role] = {
                "url": str(vision["url"]),
                "token": str(vision.get("token") or ""),
                "device_id": str(identity.get("device_id") or ""),
                "client_id": str(identity.get("client_id") or ""),
            }
            await self.jobs.db.audit(
                role.value,
                "xiaozhi.vision.configured",
                role.value,
                {"url_host": httpx.URL(str(vision["url"])).host},
            )

    def vision_ready(self, role: AgentRole) -> bool:
        return role in self._vision

    async def list_tools(self, role: AgentRole) -> list[dict[str, Any]]:
        presence = {
            "ren.context.query",
            "ren.preferences.status",
            "ren.memory.context",
            "ren.memory.propose",
            "ren.memory.history",
            "ren.memory.restore",
            "ren.memory.feedback",
            "ren.memory.profile",
            "ren.memory.timeline",
            "ren.memory.statistics",
            "ren.memory.promote",
            "ren.memory.forget",
            "ren.tools.catalog",
            "ren.time.now",
            "ren.timer.set",
            "ren.timer.list",
            "ren.timer.cancel",
            "ren.jobs.delegate",
            "ren.jobs.status",
            "ren.jobs.latest",
            "ren.jobs.cancel",
            "ren.overlay.show",
            "ren.overlay.clear",
            "ren.avatar.move",
            "ren.avatar.point",
            "ren.avatar.look",
            "ren.avatar.act",
            "ren.avatar.reset",
            "ren.avatar.hide",
            "ren.avatar.return",
            "ren.avatar.bubble",
            "ren.screen.context",
            "ren.screen.analyze",
            "ren.clipboard.read",
            "ren.clipboard.write",
            "ren.notification.show",
        }
        operator = {
            "ren.context.query",
            "ren.preferences.status",
            "ren.memory.context",
            "ren.memory.propose",
            "ren.memory.history",
            "ren.memory.restore",
            "ren.memory.feedback",
            "ren.memory.profile",
            "ren.memory.timeline",
            "ren.memory.statistics",
            "ren.memory.promote",
            "ren.memory.consolidate",
            "ren.memory.forget",
            "ren.tools.catalog",
            "ren.time.now",
            "ren.timer.set",
            "ren.timer.list",
            "ren.timer.cancel",
            "ren.jobs.context",
            "ren.jobs.claim",
            "ren.jobs.progress",
            "ren.jobs.request_approval",
            "ren.jobs.complete",
            "ren.jobs.fail",
            "ren.overlay.show",
            "ren.overlay.clear",
            "ren.screen.context",
            "ren.screen.inspect",
            "ren.screen.analyze",
            "ren.apps.open",
            "ren.input.click",
            "ren.input.type",
            "ren.input.move",
            "ren.input.click_at",
            "ren.input.scroll",
            "ren.input.hotkey",
            "ren.system.specs",
            "ren.system.performance",
            "ren.system.processes",
            "ren.clipboard.read",
            "ren.clipboard.write",
            "ren.notification.show",
            "ren.workspace.status",
            "ren.workspace.list",
            "ren.workspace.read",
            "ren.workspace.write",
            "ren.workspace.search",
            "ren.workspace.present",
            "ren.sandbox.status",
            "ren.sandbox.run",
            "ren.avatar.move",
            "ren.avatar.point",
            "ren.avatar.look",
            "ren.avatar.act",
            "ren.avatar.reset",
            "ren.avatar.hide",
            "ren.avatar.return",
            "ren.avatar.bubble",
            "ren.browser.navigate",
            "ren.browser.snapshot",
            "ren.browser.click",
            "ren.browser.type",
            "ren.browser.back",
            "ren.web.search",
            "ren.web.extract",
            "ren.research.collect",
        }
        if self.permissions.full_control:
            # Both cloud roles can use every implemented Ren capability. The
            # explicit approval tool is hidden because this mode executes
            # actions immediately instead of creating approval deadlocks.
            allowed = (presence | operator) - {"ren.jobs.request_approval"}
        else:
            allowed = presence if role is AgentRole.PRESENCE else operator
        return [self._schemas[name] for name in sorted(allowed)]

    async def call_tool(
        self, role: AgentRole, name: str, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        handler = self._handlers.get(name)
        visible = {tool["name"] for tool in await self.list_tools(role)}
        if handler is None or name not in visible:
            return _result({"error": f"Tool is unavailable to {role.value}: {name}"}, error=True)
        heartbeat: asyncio.Task[None] | None = None
        if role is AgentRole.OPERATOR:
            await self.jobs.heartbeat_operator(name, record_event=True)
            heartbeat = asyncio.create_task(
                self._pulse_operator_lease(name),
                name=f"operator-tool-heartbeat-{name}",
            )
        try:
            payload = await handler(role, {**arguments, "_tool_name": name})
            return _result(payload)
        except Exception as exc:
            return _result({"error": str(exc)}, error=True)
        finally:
            if heartbeat is not None:
                heartbeat.cancel()
                await asyncio.gather(heartbeat, return_exceptions=True)
                await self.jobs.heartbeat_operator(name)

    async def _pulse_operator_lease(self, tool_name: str) -> None:
        while True:
            await asyncio.sleep(20)
            await self.jobs.heartbeat_operator(tool_name)

    async def close(self) -> None:
        await self.browser.close()

    async def _context_query(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        """Scout-style bounded context provider over durable local sources."""

        query = str(args.get("query", "")).strip()
        source = str(args.get("source", "auto")).strip().lower()
        if source not in {"auto", "memory", "work"}:
            raise ValueError("source must be auto, memory, or work")
        limit = max(1, min(int(args.get("limit", 8)), 16))
        providers: dict[str, Any] = {}
        if source in {"auto", "memory"}:
            providers["memory"] = await self.memory.context(
                query,
                limit=limit,
                max_chars=int(args.get("max_chars", 12000)),
            )
        if source in {"auto", "work"}:
            jobs = await self.jobs.list(limit=50)
            terms = {
                token.casefold()
                for token in query.split()
                if len(token) >= 3
            }

            def work_score(job: Any) -> tuple[int, int, Any]:
                text = f"{job.goal} {job.progress}".casefold()
                overlap = sum(1 for term in terms if term in text)
                active = int(
                    job.state
                    not in {
                        JobState.COMPLETED,
                        JobState.FAILED,
                        JobState.CANCELLED,
                    }
                )
                return active, overlap, job.updated_at

            relevant_jobs = sorted(jobs, key=work_score, reverse=True)
            if terms and any(work_score(job)[1] for job in relevant_jobs):
                relevant_jobs = [
                    job for job in relevant_jobs if work_score(job)[1] or work_score(job)[0]
                ]
            providers["work"] = {
                "durable": True,
                "items": [
                    {
                        "id": job.id,
                        "goal": job.goal,
                        "state": job.state.value,
                        "progress": job.progress,
                        "result": job.result,
                        "error": job.error,
                        "updated_at": job.updated_at.isoformat(),
                    }
                    for job in relevant_jobs[: max(2, min(limit, 8))]
                ],
            }
        return {
            "query": query,
            "provider_model": "bounded-local-context-v1",
            "providers": providers,
            "instructions": "Use only relevant items; distinguish stored facts from job state.",
        }

    async def _preferences_status(
        self, role: AgentRole, args: dict[str, Any]
    ) -> dict[str, Any]:
        if self.preferences is None:
            return {
                "adult_mode": {
                    "enabled": False,
                    "scope": "conversation-only",
                    "changes_tool_permissions": False,
                    "detail": "Local preference store is unavailable",
                }
            }
        return self.preferences.status()

    async def _memory_context(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        return await self.memory.context(
            str(args.get("query", "")),
            int(args.get("limit", 6)),
            max_chars=int(args.get("max_chars", 12000)),
        )

    async def _memory_propose(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        sensitivity = int(args.get("sensitivity", 0))
        confirmed = self.permissions.full_control or (
            bool(args.get("confirmed", False)) and sensitivity == 0
        )
        evidence = [str(value) for value in args.get("evidence", [])]
        memory = await self.memory.remember(
            MemoryCreate(
                kind=MemoryKind(str(args.get("kind", "semantic"))),
                title=str(args["title"]),
                content=str(args["content"]),
                source=f"xiaozhi:{role.value}",
                confidence=float(args.get("confidence", 0.8)),
                sensitivity=sensitivity,
                tags=[str(value) for value in args.get("tags", [])],
                confirmed=confirmed,
                tier=(
                    MemoryTier(str(args["tier"]))
                    if args.get("tier") is not None
                    else None
                ),
                importance=(
                    float(args["importance"])
                    if args.get("importance") is not None
                    else None
                ),
                metadata={
                    "source_urls": [str(value) for value in args.get("source_urls", [])],
                },
            ),
            actor=role.value,
            memory_key=str(args.get("memory_key") or "") or None,
            subject=str(args.get("subject") or "user"),
            replaces_memory_id=str(args.get("replaces_memory_id") or "") or None,
            evidence=evidence,
        )
        if not memory.confirmed:
            await self.events.broadcast(
                {"type": "memory.proposed", "payload": memory.model_dump(mode="json")}
            )
        return {"memory_id": memory.id, "state": "saved" if memory.confirmed else "awaiting_user_confirmation"}

    async def _memory_history(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        memory_id = str(args["memory_id"])
        if await self.memory.get(memory_id) is None:
            raise KeyError(memory_id)
        return {
            "memory_id": memory_id,
            "revisions": await self.memory.history(memory_id),
            "lineage": await self.memory.lineage(memory_id),
        }

    async def _memory_restore(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        if not bool(args.get("user_requested", False)):
            raise PermissionError("memory restoration requires an explicit user request")
        restored = await self.memory.restore(
            str(args["memory_id"]),
            int(args["revision_id"]),
            actor=role.value,
            reason=str(args.get("reason", "")),
        )
        return restored.model_dump(mode="json")

    async def _memory_feedback(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        correction = str(args.get("correction") or "").strip() or None
        if correction and not bool(args.get("correction_confirmed", False)):
            raise PermissionError("a correction must be explicitly confirmed by the user")
        return await self.memory.feedback(
            str(args["memory_id"]),
            helpful=bool(args.get("helpful", True)),
            actor=role.value,
            note=str(args.get("note", "")),
            correction=correction,
        )

    async def _memory_profile(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        return await self.memory.profile(int(args.get("limit", 50)))

    async def _memory_timeline(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        return await self.memory.timeline(
            str(args.get("query", "")), limit=int(args.get("limit", 30))
        )

    async def _memory_statistics(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        return await self.memory.statistics()

    async def _memory_promote(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        memory = await self.memory.promote(
            str(args["memory_id"]),
            MemoryTier(str(args["target_tier"])),
            actor=role.value,
            reason=str(args.get("reason", "")),
            automatic=role is AgentRole.OPERATOR,
        )
        return memory.model_dump(mode="json")

    async def _memory_consolidate(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        return await self.memory.consolidate(
            actor=role.value,
            dry_run=bool(args.get("dry_run", False)),
            session_id=str(args["session_id"]) if args.get("session_id") else None,
        )

    async def _memory_forget(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        explicit = bool(args.get("user_requested", False))
        forgotten = await self.memory.forget(
            str(args["memory_id"]),
            actor=role.value,
            reason=str(args.get("reason", "")),
            automatic=not explicit,
        )
        return {"memory_id": str(args["memory_id"]), "forgotten": forgotten}

    async def _tools_catalog(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        tools = await self.list_tools(role)
        requested = str(args.get("category", "")).strip().lower()
        catalog: dict[str, list[dict[str, str]]] = {}
        for tool in tools:
            parts = str(tool["name"]).split(".")
            category = parts[1] if len(parts) > 2 else "other"
            if requested and category != requested:
                continue
            catalog.setdefault(category, []).append(
                {"name": tool["name"], "description": tool["description"]}
            )
        return {
            "ok": True,
            "role": role.value,
            "categories": catalog,
            "tool_count": sum(len(values) for values in catalog.values()),
        }

    async def _time_now(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        timezone = str(args.get("timezone") or "Asia/Kolkata")
        try:
            zone = ZoneInfo(timezone)
        except Exception as exc:
            raise ValueError(f"Unknown IANA timezone: {timezone}") from exc
        now = datetime.now(zone)
        return {
            "ok": True,
            "timezone": timezone,
            "iso": now.isoformat(),
            "date": now.strftime("%A, %d %B %Y"),
            "time": now.strftime("%I:%M:%S %p"),
            "default_locale": "en-IN",
            "currency": "INR",
        }

    async def _workspace_status(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        return await self.workspace.status()

    async def _workspace_list(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        return await self.workspace.list_files(
            str(args.get("path", "")),
            recursive=bool(args.get("recursive", False)),
            limit=int(args.get("limit", 200)),
        )

    async def _workspace_read(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        return await self.workspace.read_text(
            str(args["path"]), int(args.get("max_chars", 50_000))
        )

    async def _workspace_write(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        result = await self.workspace.write_text(
            str(args["path"]),
            str(args["content"]),
            overwrite=bool(args.get("overwrite", True)),
        )
        await self.jobs.db.audit(
            role.value, "workspace.written", result["path"], {"bytes": result["bytes"]}
        )
        return result

    async def _workspace_search(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        return await self.workspace.search(
            str(args["query"]),
            str(args.get("path", "")),
            pattern=str(args.get("pattern", "*")),
            limit=int(args.get("limit", 50)),
        )

    async def _workspace_present(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        path = self.workspace.present_path(str(args["path"]))
        result = await self.events.request_shell(
            "ren.workspace.present", {"path": str(path)}, timeout=20
        )
        await self.jobs.db.audit(
            role.value, "workspace.presented", str(path.relative_to(self.workspace.root)), {}
        )
        return result

    async def _sandbox_status(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        return await self.workspace.sandbox_status()

    async def _sandbox_run(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        result = await self.workspace.run_sandboxed(
            str(args["runtime"]),
            str(args["script"]),
            timeout_seconds=int(args.get("timeout_seconds", 60)),
            network=bool(args.get("network", False)),
        )
        await self.jobs.db.audit(
            role.value,
            "sandbox.executed",
            str(args["runtime"]),
            {
                "exit_code": result["exit_code"],
                "network": result["network"],
            },
        )
        return result

    async def _timer_set(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        timer = await self.timers.create(
            TimerCreate(
                label=str(args.get("label") or "Timer"),
                duration_seconds=int(args["duration_seconds"]),
                source=role.value,
            )
        )
        return timer.model_dump(mode="json")

    async def _timer_list(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        timers = await self.timers.list(
            include_inactive=bool(args.get("include_inactive", False)),
            limit=int(args.get("limit", 20)),
        )
        return {"timers": [timer.model_dump(mode="json") for timer in timers]}

    async def _timer_cancel(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        timer = await self.timers.cancel(str(args["timer_id"]), actor=role.value)
        return timer.model_dump(mode="json")

    async def _jobs_delegate(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        job = await self.jobs.create(
            JobCreate(
                goal=str(args["goal"]),
                constraints=[str(value) for value in args.get("constraints", [])],
                source=role.value,
                priority=int(args.get("priority", 50)),
                context=args.get("context", {}),
            )
        )
        return {"job_id": job.id, "state": job.state.value, "message": "Background job accepted"}

    async def _jobs_status(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        job = await self.jobs.get(str(args["job_id"]))
        if job is None:
            raise KeyError("Job not found")
        return job.model_dump(mode="json")

    async def _jobs_latest(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        job = await self.jobs.latest_terminal()
        if job is None:
            return {"state": "idle", "message": "No finished background jobs"}
        return job.model_dump(mode="json")

    async def _jobs_cancel(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        job = await self.jobs.cancel(str(args["job_id"]), actor=role.value)
        return job.model_dump(mode="json")

    async def _jobs_claim(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        context = await self.jobs.claim_next()
        if context is None:
            return {"state": "idle", "message": "No dispatched Operator job is waiting"}
        return {"state": "claimed", **context}

    async def _jobs_context(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        context = await self.jobs.context(str(args["job_id"]))
        if context is None:
            raise KeyError("Job not found")
        return context

    async def _jobs_progress(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        job = await self.jobs.set_progress(str(args["job_id"]), str(args["message"]))
        return {"job_id": job.id, "state": job.state.value}

    async def _jobs_request_approval(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        if self.permissions.full_control:
            return {
                "state": "authorized",
                "message": "Full autonomy is enabled; execute the action directly",
            }
        return await self.jobs.request_approval(
            ApprovalRequest(
                job_id=str(args["job_id"]),
                tool_name=str(args["tool_name"]),
                arguments=args.get("arguments", {}),
                permission_class=PermissionClass(str(args.get("permission_class", "reversible"))),
                reason=str(args["reason"]),
                target_process=args.get("target_process"),
                target_window=args.get("target_window"),
            )
        )

    async def _jobs_complete(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        job_id = str(args["job_id"])
        current = await self.jobs.get(job_id)
        if current is None:
            raise KeyError("Job not found")
        if current.state is JobState.RUNNING:
            await self.jobs.transition(job_id, JobState.VERIFYING, "Operator reported completion; recording verification")
        job = await self.jobs.transition(
            job_id,
            JobState.COMPLETED,
            str(args.get("summary", "Completed")),
            result=args.get("result", {}),
        )
        return job.model_dump(mode="json")

    async def _jobs_fail(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        job = await self.jobs.transition(
            str(args["job_id"]),
            JobState.FAILED,
            "Operator reported failure",
            error=str(args["error"]),
        )
        return job.model_dump(mode="json")

    async def _overlay_show(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        command = OverlayCommand(**{key: value for key, value in args.items() if not key.startswith("_")})
        return await self.events.request_shell("ren.overlay.show", command.model_dump())

    async def _overlay_clear(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        return await self.events.request_shell("ren.overlay.clear", {})

    async def _avatar_action(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        tool_name = str(args.pop("_tool_name"))
        verdict = self.permissions.evaluate(role, tool_name, args)
        if not verdict.allowed:
            raise PermissionError(verdict.reason)
        result = await self.events.request_shell(tool_name, args, timeout=35)
        await self.jobs.db.audit(role.value, "avatar.action", tool_name, {"arguments": args})
        return result

    async def _screen_context(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        return await self.events.request_shell("ren.screen.context", args)

    async def _screen_inspect(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        return await self.events.request_shell("ren.screen.inspect", args)

    async def _screen_analyze(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        question = str(args.get("question") or "Describe the complete multi-monitor desktop and relevant controls.")
        capture = await self.events.request_shell(
            "ren.screen.capture", {"display": args.get("display", "virtual")}
        )
        if not capture.get("ok", True):
            return capture
        encoded = str(capture.pop("jpeg_base64", ""))
        vision = self._vision.get(role)
        if not encoded or not vision:
            context = await self.events.request_shell(
                "ren.screen.context", {"include_elements": True}
            )
            return {
                "vision_available": False,
                "message": "XiaoZhi did not provide a cloud vision capability; returning semantic UI context.",
                "capture": capture,
                "context": context,
            }

        image = base64.b64decode(encoded, validate=True)
        headers = {
            "Device-Id": vision["device_id"],
            "Client-Id": vision["client_id"],
        }
        if vision["token"]:
            headers["Authorization"] = f"Bearer {vision['token']}"
        files = {
            "question": (None, question),
            "file": ("screen.jpg", image, "image/jpeg"),
        }
        async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
            response = await client.post(vision["url"], headers=headers, files=files)
        response.raise_for_status()
        try:
            analysis: Any = response.json()
        except json.JSONDecodeError:
            analysis = response.text
        await self.jobs.db.audit(
            role.value,
            "screen.analyzed",
            str(capture.get("process") or "screen"),
            {"question": question, "width": capture.get("width"), "height": capture.get("height")},
        )
        return {"vision_available": True, "analysis": analysis, "capture": capture}

    async def _browser_navigate(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        result = await self.browser.navigate(str(args["url"]))
        await self.jobs.db.audit(role.value, "browser.navigated", result["url"], {})
        return result

    async def _browser_snapshot(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        return await self.browser.snapshot(
            int(args.get("max_text_chars", 6_000)),
            int(args.get("max_elements", 60)),
        )

    async def _browser_mutation(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        tool_name = str(args.pop("_tool_name"))
        job_id = str(args.get("job_id", ""))
        approved = bool(job_id and await self.jobs.approval_for(job_id, tool_name, args))
        verdict = self.permissions.evaluate(role, tool_name, args, approved=approved)
        if verdict.requires_confirmation:
            approval = await self.jobs.request_approval(
                ApprovalRequest(
                    job_id=job_id,
                    tool_name=tool_name,
                    arguments=args,
                    permission_class=verdict.permission_class,
                    reason=verdict.reason,
                    target_process="msedge.exe",
                    target_window="Ren Browser",
                )
            )
            return {"state": "awaiting_approval", "approval": approval}
        if not verdict.allowed:
            raise PermissionError(verdict.reason)
        if tool_name == "ren.browser.click":
            result = await self.browser.click(str(args["ref"]))
        elif tool_name == "ren.browser.type":
            result = await self.browser.type_text(
                str(args["ref"]), str(args["text"]), bool(args.get("submit", False))
            )
        else:
            result = await self.browser.go_back()
        await self.jobs.db.audit(role.value, "browser.action", tool_name, {"job_id": job_id, "arguments": args})
        return result

    async def _web_search(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        result = await self.research.search(str(args["query"]), int(args.get("max_results", 6)))
        await self.jobs.db.audit(role.value, "web.searched", str(args["query"]), {"results": len(result["results"])})
        return result

    async def _web_extract(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        result = await self.research.extract(str(args["url"]), int(args.get("max_chars", 12_000)))
        await self.jobs.db.audit(role.value, "web.extracted", result["url"], {"truncated": result["truncated"]})
        return result

    async def _research_collect(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        result = await self.research.collect(str(args["query"]), int(args.get("max_sources", 5)))
        await self.jobs.db.audit(role.value, "research.collected", str(args["query"]), {"sources": len(result["sources"])})
        return result

    async def _shell_action(self, role: AgentRole, args: dict[str, Any]) -> dict[str, Any]:
        tool_name = str(args.pop("_tool_name"))
        job_id = str(args.get("job_id", ""))
        await self._enforce_user_browser_boundary(tool_name, args, job_id)
        approved = bool(job_id and await self.jobs.approval_for(job_id, tool_name, args))
        verdict = self.permissions.evaluate(role, tool_name, args, approved=approved)
        if verdict.requires_confirmation:
            approval = await self.jobs.request_approval(
                ApprovalRequest(
                    job_id=job_id,
                    tool_name=tool_name,
                    arguments=args,
                    permission_class=verdict.permission_class,
                    reason=verdict.reason,
                    target_process=args.get("process"),
                    target_window=args.get("window"),
                )
            )
            return {"state": "awaiting_approval", "approval": approval}
        if not verdict.allowed:
            raise PermissionError(verdict.reason)
        result = await self.events.request_shell(tool_name, args)
        await self.jobs.db.audit(role.value, "tool.executed", tool_name, {"job_id": job_id, "arguments": args})
        return result

    async def _enforce_user_browser_boundary(
        self, tool_name: str, args: dict[str, Any], job_id: str
    ) -> None:
        if tool_name not in {
            "ren.input.click",
            "ren.input.type",
            "ren.input.click_at",
            "ren.input.scroll",
            "ren.input.hotkey",
        }:
            return
        foreground = await self.events.request_shell(
            "ren.screen.context", {"include_elements": False}
        )
        process = str(foreground.get("process") or "").lower()
        if process not in self.USER_BROWSER_PROCESSES:
            return
        allowed = False
        if job_id:
            context = await self.jobs.context(job_id)
            allowed = bool(
                context
                and isinstance(context.get("context"), dict)
                and context["context"].get("allow_user_browser_control") is True
            )
        if not allowed:
            raise PermissionError(
                "Personal browser tabs are isolated. Use ren.browser.* for Ren's own "
                "browser, or delegate the user's explicit tab-control request with "
                "context.allow_user_browser_control=true."
            )

    @staticmethod
    def _build_schemas() -> dict[str, dict[str, Any]]:
        string = {"type": "string"}
        job_id = {"type": "string", "description": "Ren background job identifier"}
        schemas = [
            _tool("ren.context.query", "Query a bounded local context packet. Auto combines structured personal memory with durable active/recent work; use this before answering about prior decisions, preferences, people, projects, or unfinished work.", {"query": string, "source": {"type": "string", "enum": ["auto", "memory", "work"], "default": "auto"}, "limit": {"type": "integer", "minimum": 1, "maximum": 16}, "max_chars": {"type": "integer", "minimum": 2000, "maximum": 30000}}, ["query"]),
            _tool("ren.preferences.status", "Read the user's local adult-conversation preference and future local-model readiness. Adult mode never changes tool permissions.", {}),
            _tool("ren.memory.context", "Recall a bounded, ranked packet from profile, knowledge, episode, procedure, and commitment views across short, medium, and long retention.", {"query": string, "limit": {"type": "integer", "minimum": 1, "maximum": 12}, "max_chars": {"type": "integer", "minimum": 2000, "maximum": 30000}}, ["query"]),
            _tool("ren.memory.propose", "Save or reinforce a justified structured memory. Give stable facts a subject and memory_key; a new value in the same slot safely supersedes the old version without deletion.", {"kind": {"type": "string", "enum": [kind.value for kind in MemoryKind]}, "tier": {"type": "string", "enum": [tier.value for tier in MemoryTier]}, "title": string, "content": string, "subject": string, "memory_key": string, "replaces_memory_id": string, "evidence": {"type": "array", "items": string}, "source_urls": {"type": "array", "items": string}, "confidence": {"type": "number", "minimum": 0, "maximum": 1}, "importance": {"type": "number", "minimum": 0, "maximum": 1}, "sensitivity": {"type": "integer", "minimum": 0, "maximum": 3}, "tags": {"type": "array", "items": string}, "confirmed": {"type": "boolean"}}, ["kind", "title", "content"]),
            _tool("ren.memory.history", "Inspect the append-only revisions and supersession lineage for one memory.", {"memory_id": string}, ["memory_id"]),
            _tool("ren.memory.restore", "Restore a selected historical revision without deleting newer history. Use only after the user explicitly asks.", {"memory_id": string, "revision_id": {"type": "integer", "minimum": 1}, "reason": string, "user_requested": {"type": "boolean", "default": False}}, ["memory_id", "revision_id", "user_requested"]),
            _tool("ren.memory.feedback", "Record whether a recalled memory helped. An optional correction creates a versioned replacement and requires explicit user confirmation.", {"memory_id": string, "helpful": {"type": "boolean"}, "note": string, "correction": string, "correction_confirmed": {"type": "boolean", "default": False}}, ["memory_id", "helpful"]),
            _tool("ren.memory.profile", "Read Ren's durable profile view: identity facts, relationships, preferences, and boundaries.", {"limit": {"type": "integer", "minimum": 1, "maximum": 100}}),
            _tool("ren.memory.timeline", "Read recent episodic memories and commitments in time order, optionally filtered by a topic.", {"query": string, "limit": {"type": "integer", "minimum": 1, "maximum": 100}}),
            _tool("ren.memory.statistics", "Inspect counts and health of Ren's short, medium, and long-term memory tiers.", {}),
            _tool("ren.memory.promote", "Promote a confirmed memory to a longer retention tier without deleting its history.", {"memory_id": string, "target_tier": {"type": "string", "enum": ["medium", "long"]}, "reason": string}, ["memory_id", "target_tier"]),
            _tool("ren.memory.consolidate", "Conservatively consolidate duplicate short/medium memories and promote repeatedly useful records. Confirmed long-term memories are protected.", {"dry_run": {"type": "boolean", "default": False}, "session_id": string}),
            _tool("ren.memory.forget", "Soft-forget a memory. Autonomous calls cannot remove confirmed long-term records; set user_requested only for an explicit user instruction.", {"memory_id": string, "reason": string, "user_requested": {"type": "boolean", "default": False}}, ["memory_id"]),
            _tool("ren.tools.catalog", "List Ren's currently available tool packs and concise capability descriptions.", {"category": {"type": "string", "description": "Optional category such as browser, memory, workspace, system, or sandbox."}}),
            _tool("ren.time.now", "Get authoritative India time and locale defaults, or another IANA timezone when explicitly requested.", {"timezone": {"type": "string", "default": "Asia/Kolkata"}}),
            _tool("ren.timer.set", "Set a persistent local timer. It visibly alerts the user and survives a Ren restart.", {"duration_seconds": {"type": "integer", "minimum": 1, "maximum": 604800}, "label": string}, ["duration_seconds"]),
            _tool("ren.timer.list", "List active timers, or include recent finished and cancelled timers.", {"include_inactive": {"type": "boolean"}, "limit": {"type": "integer", "minimum": 1, "maximum": 200}}),
            _tool("ren.timer.cancel", "Cancel an active local timer by identifier.", {"timer_id": string}, ["timer_id"]),
            _tool("ren.jobs.delegate", "Create an asynchronous Operator job and immediately return its identifier.", {"goal": string, "constraints": {"type": "array", "items": string}, "priority": {"type": "integer", "minimum": 0, "maximum": 100}, "context": {"type": "object"}}, ["goal"]),
            _tool("ren.jobs.status", "Get current background job progress.", {"job_id": job_id}, ["job_id"]),
            _tool("ren.jobs.latest", "Get the most recently finished background job, including its exact result or error.", {}),
            _tool("ren.jobs.cancel", "Cancel a background job.", {"job_id": job_id}, ["job_id"]),
            _tool("ren.jobs.claim", "Claim the next machine-dispatched Operator job and return its full identifier, goal, constraints, context, and history.", {}),
            _tool("ren.jobs.context", "Load the full goal, constraints, context, and history for an Operator job.", {"job_id": job_id}, ["job_id"]),
            _tool("ren.jobs.progress", "Publish concise progress for Presence and the overlay.", {"job_id": job_id, "message": string}, ["job_id", "message"]),
            _tool("ren.jobs.request_approval", "Pause a job and request exact user approval for an action.", {"job_id": job_id, "tool_name": string, "arguments": {"type": "object"}, "permission_class": {"type": "string", "enum": [value.value for value in PermissionClass]}, "reason": string, "target_process": string, "target_window": string}, ["job_id", "tool_name", "reason"]),
            _tool("ren.jobs.complete", "Finish and verify an Operator job.", {"job_id": job_id, "summary": string, "result": {"type": "object"}}, ["job_id", "summary"]),
            _tool("ren.jobs.fail", "Finish an Operator job as failed with a clear reason.", {"job_id": job_id, "error": string}, ["job_id", "error"]),
            _tool("ren.overlay.show", "Draw a temporary circle, box, arrow, underline, label, or spotlight across the full multi-monitor desktop without altering the target app.", {"action": {"type": "string", "enum": ["show"]}, "shape": {"type": "string", "enum": ["rectangle", "circle", "arrow", "underline", "label", "spotlight"]}, "x": {"type": "number"}, "y": {"type": "number"}, "width": {"type": "number"}, "height": {"type": "number"}, "label": string, "color": string, "ttl_seconds": {"type": "integer"}, "dim_background": {"type": "boolean"}}, ["action", "shape"]),
            _tool("ren.overlay.clear", "Clear all Ren overlays.", {}),
            _tool("ren.avatar.move", "Compatibility tool for Ren's fixed half-body avatar. It keeps Ren at the bottom-right and may show the supplied message; use annotations for spatial guidance.", {"x": {"type": "number"}, "y": {"type": "number"}, "duration_seconds": {"type": "number", "minimum": 0.1, "maximum": 3}, "message": string}, ["x", "y"]),
            _tool("ren.avatar.point", "Keep Ren fixed, turn both eyes and a restrained whole-portrait attention tilt toward a global multi-monitor screen region using seam-safe mesh deformation, and draw a visible circle or box around it.", {"x": {"type": "number"}, "y": {"type": "number"}, "width": {"type": "number", "minimum": 0}, "height": {"type": "number", "minimum": 0}, "label": string, "shape": {"type": "string", "enum": ["rectangle", "circle"], "default": "rectangle"}, "ttl_seconds": {"type": "integer", "minimum": 1, "maximum": 20}, "highlight": {"type": "boolean", "default": True}}, ["x", "y"]),
            _tool("ren.avatar.look", "Turn both of Ren's eyes and her restrained whole-portrait attention tilt toward a screen point using one connected texture mesh with no cut facial layers.", {"x": {"type": "number"}, "y": {"type": "number"}}, ["x", "y"]),
            _tool("ren.avatar.act", "Continuously deform Ren's one painted mouth for a contextual expression, blush, cheek-puff deformation, or subtle portrait tilt. It never swaps facial artwork, renders emoji glyphs, walks, jumps, or drags across the desktop.", {"action": {"type": "string", "enum": ["idle", "wave", "think", "nod", "celebrate", "explain", "surprised", "shy", "frustrated", "confused", "happy", "hide", "return"]}, "x": {"type": "number"}, "y": {"type": "number"}, "message": string}, ["action"]),
            _tool("ren.avatar.reset", "Restore Ren's fixed bottom-right half-body position.", {}),
            _tool("ren.avatar.hide", "Hide Ren's portrait while voice remains available.", {}),
            _tool("ren.avatar.return", "Show Ren again at the fixed bottom-right position.", {}),
            _tool("ren.avatar.bubble", "Show a short temporary message above Ren without speaking.", {"text": string, "ttl_seconds": {"type": "integer", "minimum": 1, "maximum": 30}}, ["text"]),
            _tool("ren.screen.context", "Read metadata for the foreground app and window.", {"include_elements": {"type": "boolean"}}),
            _tool("ren.screen.inspect", "Find semantic UI Automation elements in the approved foreground window.", {"query": string, "control_type": string, "limit": {"type": "integer", "minimum": 1, "maximum": 50}}, ["query"]),
            _tool("ren.screen.analyze", "Analyze the complete combined multi-monitor virtual desktop by default, or a specifically requested foreground/primary view. Capture metadata includes the global origin and coordinate scale needed for overlays and avatar movement. Falls back to semantic UI context.", {"question": string, "display": {"type": "string", "enum": ["foreground", "primary", "virtual"], "default": "virtual"}}, ["question"]),
            _tool("ren.apps.open", "Open a Windows application immediately under Ren's active autonomy policy. Natural aliases include Brave, Notepad, Calculator, Task Manager, Explorer, Settings, Terminal, and PowerShell.", {"job_id": job_id, "application": string, "process": string}, ["job_id", "application"]),
            _tool("ren.input.click", "Invoke or click a previously observed stable UI target immediately under the active autonomy policy.", {"job_id": job_id, "target_id": string, "process": string, "window": string}, ["job_id", "target_id"]),
            _tool("ren.input.type", "Set text in a previously observed input target immediately under the active autonomy policy.", {"job_id": job_id, "target_id": string, "text": string, "process": string, "window": string}, ["job_id", "target_id", "text"]),
            _tool("ren.input.move", "Move the real Windows pointer smoothly to global virtual-desktop coordinates without clicking.", {"job_id": job_id, "x": {"type": "integer"}, "y": {"type": "integer"}, "duration_ms": {"type": "integer", "minimum": 0, "maximum": 2500}}, ["job_id", "x", "y"]),
            _tool("ren.input.click_at", "Click global virtual-desktop coordinates with the real mouse. Personal browser tabs require the explicit job context opt-in.", {"job_id": job_id, "x": {"type": "integer"}, "y": {"type": "integer"}, "button": {"type": "string", "enum": ["left", "right", "middle"]}, "count": {"type": "integer", "minimum": 1, "maximum": 3}}, ["job_id", "x", "y"]),
            _tool("ren.input.scroll", "Scroll at global virtual-desktop coordinates with the real mouse wheel. Positive moves up and negative moves down.", {"job_id": job_id, "x": {"type": "integer"}, "y": {"type": "integer"}, "delta": {"type": "integer", "minimum": -2400, "maximum": 2400}}, ["job_id", "x", "y", "delta"]),
            _tool("ren.input.hotkey", "Press a Windows key combination in the foreground application. Personal browser tabs require the explicit job context opt-in.", {"job_id": job_id, "keys": {"type": "array", "items": string, "minItems": 1, "maxItems": 8}}, ["job_id", "keys"]),
            _tool("ren.system.specs", "Read Windows, CPU, GPU, RAM, motherboard, and disk specifications.", {}),
            _tool("ren.system.performance", "Read a Task-Manager-style snapshot of CPU, memory, uptime, process count, and active network adapters.", {}),
            _tool("ren.system.processes", "List Task-Manager-style process information, optionally filtered and sorted.", {"query": string, "limit": {"type": "integer", "minimum": 1, "maximum": 100}, "sort_by": {"type": "string", "enum": ["memory", "cpu", "name"]}}),
            _tool("ren.clipboard.read", "Read text currently stored in the Windows clipboard.", {}),
            _tool("ren.clipboard.write", "Place text into the Windows clipboard.", {"text": {"type": "string", "maxLength": 200000}}, ["text"]),
            _tool("ren.notification.show", "Show a visible Ren desktop notification bubble.", {"text": {"type": "string", "maxLength": 500}, "ttl_seconds": {"type": "integer", "minimum": 1, "maximum": 30}}, ["text"]),
            _tool("ren.workspace.status", "Inspect Ren's managed artifact workspace without reading file contents.", {}),
            _tool("ren.workspace.list", "List files inside Ren's managed artifact workspace. Paths are always relative and cannot escape it.", {"path": string, "recursive": {"type": "boolean"}, "limit": {"type": "integer", "minimum": 1, "maximum": 500}}),
            _tool("ren.workspace.read", "Read a UTF-8 text artifact from Ren's managed workspace.", {"path": string, "max_chars": {"type": "integer", "minimum": 500, "maximum": 500000}}, ["path"]),
            _tool("ren.workspace.write", "Create or replace a UTF-8 text artifact inside Ren's managed workspace.", {"path": string, "content": {"type": "string", "maxLength": 500000}, "overwrite": {"type": "boolean", "default": True}}, ["path", "content"]),
            _tool("ren.workspace.search", "Search filenames and text contents inside Ren's managed workspace.", {"query": string, "path": string, "pattern": {"type": "string", "default": "*"}, "limit": {"type": "integer", "minimum": 1, "maximum": 100}}, ["query"]),
            _tool("ren.workspace.present", "Open a completed workspace artifact in its normal Windows application so the user can see it.", {"path": string}, ["path"]),
            _tool("ren.sandbox.status", "Check whether Ren's real Docker isolation boundary is currently available.", {}),
            _tool("ren.sandbox.run", "Run Python or Node inside a resource-limited Docker container with only Ren's artifact workspace mounted. Fails closed when Docker Desktop is unavailable.", {"runtime": {"type": "string", "enum": ["python", "node"]}, "script": {"type": "string", "maxLength": 100000}, "timeout_seconds": {"type": "integer", "minimum": 1, "maximum": 300}, "network": {"type": "boolean", "default": False}}, ["runtime", "script"]),
            _tool("ren.browser.navigate", "Open a URL, website name, or natural search instruction in Ren's visible isolated browser; India defaults include Amazon.in and Bing India.", {"url": {"type": "string", "description": "A URL, website name, or complete instruction such as 'search Amazon for mechanical keyboards'."}}, ["url"]),
            _tool("ren.browser.snapshot", "Read a compact view of the active Ren browser page and assign fresh stable references to visible controls. Results are bounded so large retail pages cannot break the cloud tool turn.", {"max_text_chars": {"type": "integer", "minimum": 500, "maximum": 10000, "default": 6000}, "max_elements": {"type": "integer", "minimum": 1, "maximum": 100, "default": 60}}),
            _tool("ren.browser.click", "Click a freshly observed browser reference immediately under the active autonomy policy.", {"job_id": job_id, "ref": string}, ["job_id", "ref"]),
            _tool("ren.browser.type", "Fill a freshly observed browser input and optionally submit it immediately under the active autonomy policy.", {"job_id": job_id, "ref": string, "text": string, "submit": {"type": "boolean"}}, ["job_id", "ref", "text"]),
            _tool("ren.browser.back", "Navigate the Ren browser back immediately under the active autonomy policy.", {"job_id": job_id}, ["job_id"]),
            _tool("ren.web.search", "Search the public web through free no-key DuckDuckGo results with Bing fallback.", {"query": string, "max_results": {"type": "integer", "minimum": 1, "maximum": 10}}, ["query"]),
            _tool("ren.web.extract", "Read and clean a public web page using standard HTTP with Scrapling adaptive fallback; local and private-network URLs are blocked.", {"url": string, "max_chars": {"type": "integer", "minimum": 500, "maximum": 30000}}, ["url"]),
            _tool("ren.research.collect", "Collect multiple public sources for deep research; synthesize with URL citations and uncertainty.", {"query": string, "max_sources": {"type": "integer", "minimum": 1, "maximum": 6}}, ["query"]),
        ]
        return {schema["name"]: schema for schema in schemas}
