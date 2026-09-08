from __future__ import annotations

import asyncio
import hashlib
import json
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from websockets.exceptions import ConnectionClosed

from .adk_runtime import AdkRuntime
from .ambient import AmbientObserver
from .antigravity import AntigravityCliService
from .autocompany import CompanyService
from .browser import BrowserController
from .capabilities import CapabilityService
from .config import Settings, load_settings
from .codex_cli import CodexCliService
from .database import Database
from .events import EventHub
from .files import UserFileService
from .graph_memory import GraphMemoryService
from .skills import SkillService
from .integrations import IntegrationManager
from .jobs import JobDirector
from .memory import MemoryStore
from .memory_curator import MemoryCurator
from .models import (
    AgentRole,
    ApprovalDecision,
    GmailConfiguration,
    JobCreate,
    MemoryCreate,
    MonitorCreate,
    ProfileEntryUpdate,
    SignalCreate,
    TimerCreate,
    WhatsAppConfiguration,
)
from .permissions import PermissionEngine
from .persona import PersonaService
from .preferences import AdultModeUpdate, PreferenceStore
from .proactive import ProactiveIntelligenceService
from .profile import UserProfileService
from .research_director import ResearchDirector
from .speech_quality import evaluate_corpus
from .timers import TimerService
from .telegram import TelegramService
from .tools import RenToolRouter
from .xiaozhi import XiaoZhiManager


class Runtime:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.database = Database(settings.database_path)
        self.events = EventHub()
        self.memory = MemoryStore(self.database)
        self.profile = UserProfileService(self.database)
        self.graph = GraphMemoryService(self.database, settings.data_dir)
        self.curator = MemoryCurator(
            self.database,
            self.memory,
            self.events,
            settings.data_dir / "memory" / "briefing.md",
            graph=self.graph,
        )
        self.jobs = JobDirector(self.database, self.events)
        self.timers = TimerService(self.database, self.events)
        self.telegram = TelegramService(
            self.database, self.events, settings.telegram, settings.data_dir
        )
        self.persona = PersonaService(self.database, settings.timezone)
        self.proactive = ProactiveIntelligenceService(
            self.database, self.events, self.jobs, alert_callback=self._handle_proactive_alert
        )
        self.research = ResearchDirector(
            self.database,
            self.memory,
            self.events,
            self.proactive,
            settings.research,
            settings.data_dir / "research" / "briefing.md",
            settings.timezone,
            curator=self.curator,
            graph=self.graph,
        )
        self.integrations = IntegrationManager(settings.data_dir, self.proactive)
        self.permissions = PermissionEngine(settings.permissions)
        self.preferences = PreferenceStore(
            settings.data_dir / "preferences.dat", settings.adult_mode
        )
        source_root = Path(__file__).resolve().parents[4]
        project_root = source_root if (source_root / ".git").exists() else Path.cwd()
        file_roots = [Path(root) for root in settings.files.roots] or [
            Path.home(),
            project_root,
        ]
        self.files = UserFileService(file_roots)
        self.agy = AntigravityCliService(settings.antigravity)
        self.company = CompanyService(
            self.database,
            self.events,
            self.agy,
            settings.company,
            settings.data_dir,
            settings.timezone,
        )
        self.codex = CodexCliService(
            project_root, settings.data_dir / "workspace"
        )
        self.capabilities = CapabilityService(project_root)
        self.skills = SkillService(
            self.database,
            settings.data_dir,
            self.capabilities,
            graph=self.graph,
        )
        self.tools = RenToolRouter(
            self.jobs,
            self.memory,
            self.timers,
            self.events,
            self.permissions,
            settings.data_dir / "browser-profile",
            settings.data_dir / "workspace",
            preferences=self.preferences,
            curator=self.curator,
            proactive=self.proactive,
            integrations=self.integrations,
            codex=self.codex,
            capabilities=self.capabilities,
            research_director=self.research,
            persona=self.persona,
            files=self.files,
            company=self.company,
            agy=self.agy,
            profile=self.profile,
            graph=self.graph,
            skills=self.skills,
            telegram=self.telegram,
        )
        self.xiaozhi = XiaoZhiManager(settings, self.events, self.tools)
        self.tools.set_agent_status_provider(
            lambda: {role.value: self.xiaozhi.status(role) for role in AgentRole}
        )
        self.telegram.set_inbound_handler(self.xiaozhi.notify_external_message)
        self.telegram.set_exchange_handler(self._record_telegram_exchange)
        self.telegram.set_voice_renderer(self._render_telegram_voice)
        self.xiaozhi.set_conversation_observer(self._record_conversation_event)
        self.ambient = AmbientObserver(
            self.events,
            self.proactive,
            sensitive_processes=settings.proactive_speech.sensitive_processes,
            interrupting_processes=settings.proactive_speech.interrupting_processes,
        )
        self.tools.ambient = self.ambient
        self.company.set_presence_notify(self.xiaozhi.notify_company_result)
        self.adk = AdkRuntime()
        self._presence_user_text = ""
        self._presence_assistant_parts: list[str] = []
        self._memory_maintenance_task: asyncio.Task[None] | None = None
        self._shutdown_lock = asyncio.Lock()
        self._prepared_shutdown = False
        self.jobs.set_operator_dispatch(
            lambda job: self.adk.dispatch_external(
                job, self.xiaozhi.dispatch_operator_job
            )
        )
        self.jobs.set_completion_notify(self._record_and_notify_job_result)
        self.timers.set_notifier(self._notify_timer)
        self.xiaozhi.set_operator_ready_callback(self.jobs.wake)
        self.xiaozhi.set_operator_disconnect_callback(
            self.jobs.operator_disconnected
        )
        self.curator.set_dispatch(self.xiaozhi.dispatch_memory_curation)
        self.xiaozhi.set_memory_ready_callback(self.curator.wake)
        self.xiaozhi.set_memory_disconnect_callback(self.curator.recover_claims)
        self.research.set_dispatch(self.xiaozhi.dispatch_research_mission)
        self.research.set_notifier(self._notify_research_finding)
        self.research.set_opinion_recorder(self._record_researched_opinion)
        self.xiaozhi.set_research_ready_callback(self.research.wake)
        self.xiaozhi.set_research_disconnect_callback(self.research.recover_claims)
        self.events.set_tool_shell_ready_callback(self.jobs.wake)

    async def _record_researched_opinion(self, finding: dict[str, Any]) -> None:
        digest = hashlib.sha256(
            str(finding["topic_id"]).encode("utf-8")
        ).hexdigest()[:16]
        evidence = [str(value) for value in finding.get("evidence", [])]
        evidence.extend(str(value) for value in finding.get("source_urls", []))
        await self.persona.record_opinion(
            self.memory,
            key=f"persona.opinion.researched.{digest}",
            title=str(finding["title"]),
            content=str(finding["position"]),
            evidence=evidence,
            actor="research",
            confidence=float(finding.get("opinion_confidence", 0.5)),
        )

    @property
    def active(self) -> bool:
        """Whether the long-lived runtime services are ready for a Shell."""

        return not self._prepared_shutdown

    async def _record_and_notify_job_result(self, job: Any) -> None:
        try:
            learned = await self.memory.record_task_outcome(
                job_id=job.id,
                goal=job.goal,
                state=job.state.value,
                progress=job.progress,
                result=job.result,
                error=job.error,
                source=job.source,
            )
            await self.curator.enqueue(
                learned, event_type="operator_outcome", source_role="operator"
            )
        except Exception as exc:
            await self.database.audit(
                "memory-growth",
                "memory.task_learning_failed",
                job.id,
                {"error": str(exc), "state": job.state.value},
            )
        # Result delivery remains guaranteed even if optional learning fails.
        try:
            if job.state.value == "completed":
                await self.persona.apply_event("job_completed")
            elif job.state.value == "failed":
                await self.persona.apply_event("job_failed")
        except Exception as exc:
            await self.database.audit(
                "persona",
                "persona.mood_update_failed",
                job.id,
                {"event": f"job_{job.state.value}", "error": str(exc)},
            )
        notifications: list[Any] = [self.xiaozhi.notify_job_result(job)]
        if (
            self.settings.telegram.notify_requested_jobs
            and str(job.source).casefold() in {"presence", "telegram"}
        ):
            notifications.append(
                self.telegram.send_message(
                    f"Ren background work {job.state.value}: {job.goal}\n"
                    f"{job.progress or job.error or 'Open Ren for the full result.'}",
                    kind="requested_job",
                )
            )
        await asyncio.gather(*notifications, return_exceptions=True)

    async def _record_telegram_exchange(self, user_text: str, reply_text: str) -> None:
        exchange = await self.memory.record_exchange(
            user_text, reply_text, source="telegram:presence"
        )
        await self.curator.enqueue(
            exchange, event_type="presence_exchange", source_role="presence"
        )
        await self.persona.apply_event("conversation")

    async def _render_telegram_voice(self, text: str) -> tuple[bytes, str]:
        output = (self.settings.data_dir / "tmp" / f"telegram-voice-{uuid4()}.mp3").resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        result = await self.events.request_shell(
            "ren.audio.render_voice",
            {"text": text[:1000], "output_path": str(output)},
            timeout=45,
        )
        if not result.get("ok"):
            raise RuntimeError(str(result.get("error") or "Voice rendering failed"))
        path = Path(str(result.get("path") or "")).resolve()
        allowed = (self.settings.data_dir / "tmp").resolve()
        if path.parent != allowed or not path.is_file():
            raise RuntimeError("Voice renderer returned an invalid path")
        try:
            return await asyncio.to_thread(path.read_bytes), path.name
        finally:
            path.unlink(missing_ok=True)

    async def _notify_timer(self, timer: Any) -> None:
        try:
            await self.persona.apply_event("timer_fired", intensity=0.5)
        except Exception as exc:
            await self.database.audit(
                "persona",
                "persona.mood_update_failed",
                str(getattr(timer, "id", None)),
                {"event": "timer_fired", "error": str(exc)},
            )
        notifications: list[Any] = [self.xiaozhi.notify_timer(timer)]
        if self.settings.telegram.notify_timers:
            notifications.append(
                self.telegram.send_message(
                    f"Timer finished: {timer.label}", kind="timer"
                )
            )
        await asyncio.gather(*notifications, return_exceptions=True)

    async def _notify_research_finding(self, finding: dict[str, Any]) -> bool:
        try:
            await self.persona.apply_event("research_finding", intensity=0.6)
        except Exception as exc:
            await self.database.audit(
                "persona",
                "persona.mood_update_failed",
                str(finding.get("id")),
                {"event": "research_finding", "error": str(exc)},
            )
        notifications: list[Any] = [self.xiaozhi.notify_research_finding(finding)]
        if (
            self.settings.telegram.notify_important_research
            and finding.get("notification_reason") == "opinion-gap"
        ):
            notifications.append(
                self.telegram.send_message(
                    "Ren Research: "
                    f"{finding.get('title', 'New finding')}\n"
                    f"{finding.get('why_it_matters') or finding.get('summary') or ''}",
                    kind="important_research",
                )
            )
        delivered = await asyncio.gather(*notifications, return_exceptions=True)
        return any(result is True for result in delivered)

    async def start(self) -> None:
        await self.database.initialize()
        await self.preferences.initialize()
        await self.graph.initialize()
        await self.skills.initialize()
        if self.tools.skills is not None:
            self.tools._load_cached_skills_sync()
        await self.persona.initialize()
        await self.persona.ensure_persona_seed(self.memory)
        await self.memory.start_session(metadata={"source": "ren-core"})
        await self.curator.start()
        await self.proactive.start()
        await self.integrations.start()
        if self.permissions.full_control:
            await self.jobs.release_approval_holds()
        await self.xiaozhi.start()
        await self.telegram.start()
        await self.research.start()
        await self.timers.start()
        await self.jobs.start()
        await self.ambient.start()
        await self.company.start()
        self._memory_maintenance_task = asyncio.create_task(
            self._maintain_memory(), name="ren-memory-maintenance"
        )

    async def stop(self) -> None:
        await self.prepare_shutdown()
        await asyncio.gather(
            self.integrations.close(),
            self.telegram.close(),
            self.tools.close(),
            return_exceptions=True,
        )

    async def prepare_shutdown(self) -> dict[str, Any]:
        """Quiesce cloud/tool activity and archive memory before Shell exits."""

        async with self._shutdown_lock:
            if self._prepared_shutdown:
                return {"prepared": True, "already_prepared": True, "errors": []}
            errors: list[str] = []
            if self._memory_maintenance_task is not None:
                self._memory_maintenance_task.cancel()
                await asyncio.gather(
                    self._memory_maintenance_task, return_exceptions=True
                )
                self._memory_maintenance_task = None
            shutdown_results = await asyncio.gather(
                self.integrations.stop(),
                self.telegram.stop(),
                self.proactive.stop(),
                self.research.stop(),
                self.jobs.stop(),
                self.timers.stop(),
                self.xiaozhi.stop(),
                self.curator.stop(),
                self.ambient.stop(),
                self.company.stop(),
                return_exceptions=True,
            )
            errors.extend(
                str(result)
                for result in shutdown_results
                if isinstance(result, BaseException)
            )
            archive: dict[str, Any] = {}
            try:
                archive = await self.memory.end_session(actor="ren-core")
            except Exception as exc:
                errors.append(f"memory: {exc}")
            try:
                await self.tools.suspend()
            except Exception as exc:
                errors.append(f"tools: {exc}")
            self._prepared_shutdown = True
            return {
                "prepared": True,
                "already_prepared": False,
                "memory": archive,
                "errors": errors,
            }

    async def ensure_active(self) -> dict[str, Any]:
        """Reactivate a core that survived after its previous Shell exited.

        Ren Core can be started independently of Ren Shell. In that topology the
        Shell's graceful shutdown archives memory and quiesces cloud sessions,
        but it cannot terminate a process it does not own. A later Shell must
        therefore resume the runtime instead of accepting a merely healthy HTTP
        endpoint whose agents and workers are still stopped.
        """

        async with self._shutdown_lock:
            if not self._prepared_shutdown:
                return {"active": True, "reactivated": False, "errors": []}

            errors: list[str] = []
            try:
                await self.memory.start_session(metadata={"source": "ren-core-resume"})
                await self.curator.start()
                await self.proactive.start()
                await self.integrations.start()
                if self.permissions.full_control:
                    await self.jobs.release_approval_holds()
                await self.xiaozhi.start()
                await self.telegram.start()
                await self.research.start()
                await self.timers.start()
                await self.jobs.start()
                await self.ambient.start()
                await self.company.start()
                self._memory_maintenance_task = asyncio.create_task(
                    self._maintain_memory(), name="ren-memory-maintenance"
                )
                self._presence_user_text = ""
                self._presence_assistant_parts.clear()
                self._prepared_shutdown = False
            except Exception as exc:
                errors.append(str(exc))
                await asyncio.gather(
                    self.integrations.stop(),
                    self.telegram.stop(),
                    self.proactive.stop(),
                    self.research.stop(),
                    self.jobs.stop(),
                    self.timers.stop(),
                    self.xiaozhi.stop(),
                    self.curator.stop(),
                    self.ambient.stop(),
                    self.company.stop(),
                    return_exceptions=True,
                )
                try:
                    await self.memory.end_session(actor="ren-core-resume-failed")
                except Exception as memory_exc:
                    errors.append(f"memory: {memory_exc}")

            return {
                "active": not self._prepared_shutdown,
                "reactivated": not self._prepared_shutdown,
                "errors": errors,
            }

    async def _handle_proactive_alert(self, alert: dict[str, Any]) -> None:
        try:
            if not getattr(self, "xiaozhi", None):
                return
            policy = self.settings.proactive_speech
            severity_scores = {
                "info": 0.35, "low": 0.50, "medium": 0.72,
                "high": 0.88, "critical": 1.0,
            }
            score = max(
                severity_scores.get(str(alert.get("severity") or "info"), 0.0),
                float(alert.get("speech_score") or 0.0),
            )
            activity = self.events.desktop_activity(limit=4)
            reason = self.ambient.interruption_context(activity) or "allowed"
            hour = datetime.now(ZoneInfo(self.settings.timezone)).hour
            start, end = policy.quiet_start_hour, policy.quiet_end_hour
            quiet = start <= hour < end if start < end else hour >= start or hour < end
            if not policy.enabled:
                reason = "disabled"
            elif quiet and str(alert.get("severity")) != "critical":
                reason = "quiet-hours"
            elif "message" in str(alert.get("title") or "").casefold():
                reason = "private-message"
            elif score < policy.minimum_score:
                reason = "below-threshold"
            await self.events.broadcast({
                "type": "proactive.speech_decision",
                "payload": {
                    "alert_id": alert.get("id"), "spoken": reason == "allowed",
                    "score": score, "threshold": policy.minimum_score, "reason": reason,
                },
            })
            if reason != "allowed":
                return
            session = self.xiaozhi.sessions.get(AgentRole.PRESENCE)
            if not session:
                return
            title = str(alert.get("title") or "")
            summary = str(alert.get("summary") or "")
            msg = f"[System Alert] {title}\n{summary}"
            await session.trigger_text_probe(msg)
        except Exception:
            pass

    async def _record_conversation_event(
        self, role: AgentRole, message: dict[str, Any]
    ) -> None:
        if role is not AgentRole.PRESENCE or message.get("_ren_internal") is True:
            return
        message_type = message.get("type")
        if message_type == "stt":
            text = str(message.get("text") or "").strip()
            if text:
                self._presence_user_text = text
                self._presence_assistant_parts.clear()
            return
        if message_type != "tts":
            return
        text = str(message.get("text") or "").strip()
        if text and (not self._presence_assistant_parts or self._presence_assistant_parts[-1] != text):
            self._presence_assistant_parts.append(text)
        if message.get("state") != "stop" or not self._presence_user_text:
            return
        user_text = self._presence_user_text
        assistant_text = " ".join(self._presence_assistant_parts)
        self._presence_user_text = ""
        self._presence_assistant_parts.clear()
        exchange = await self.memory.record_exchange(
            user_text,
            assistant_text,
            source="xiaozhi:presence",
        )
        await self.curator.enqueue(
            exchange, event_type="presence_exchange", source_role="presence"
        )
        try:
            await self.persona.apply_event("conversation")
        except Exception as exc:
            await self.database.audit(
                "persona",
                "persona.mood_update_failed",
                None,
                {"event": "conversation", "error": str(exc)},
            )

    async def _maintain_memory(self) -> None:
        while True:
            await asyncio.sleep(15 * 60)
            try:
                await self.memory.consolidate(
                    actor="memory-maintenance", dry_run=False
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await self.database.audit(
                    "memory-maintenance",
                    "memory.consolidation_failed",
                    None,
                    {"error": str(exc)},
                )


def create_app(settings: Settings | None = None) -> FastAPI:
    configured = settings or load_settings()
    runtime = Runtime(configured)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await runtime.start()
        yield
        await runtime.stop()

    app = FastAPI(title="Ren Core", version="0.1.0", lifespan=lifespan)
    app.state.runtime = runtime

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": "0.1.0",
            "runtime": {"active": runtime.active},
            "shells": runtime.events.connected_shells,
            "tool_shells": runtime.events.connected_tool_shells,
            "permissions": {
                "mode": "full_control" if runtime.permissions.full_control else "guarded",
                "full_control": runtime.permissions.full_control,
                "interactive_approvals": not runtime.permissions.full_control,
            },
            "experience": runtime.preferences.status(),
            "locale": {
                "language": runtime.settings.language,
                "region": runtime.settings.region,
                "timezone": runtime.settings.timezone,
                "currency": runtime.settings.currency,
            },
            "adk": {
                "available": runtime.adk.status.available,
                "version": runtime.adk.status.version,
                "mode": runtime.adk.status.mode,
                "detail": runtime.adk.status.detail,
            },
            "agents": {
                role.value: runtime.xiaozhi.status(role) for role in AgentRole
            },
        }

    @app.get("/api/v1/agents")
    async def agents() -> list[dict[str, Any]]:
        return [runtime.xiaozhi.status(role) for role in AgentRole]

    @app.get("/api/v1/mcp/health")
    async def mcp_health() -> dict[str, Any]:
        return await runtime.tools.mcp_health()

    @app.get("/api/v1/preferences")
    async def preferences() -> dict[str, Any]:
        return runtime.preferences.status()

    @app.put("/api/v1/preferences/adult-mode")
    async def update_adult_mode(update: AdultModeUpdate) -> dict[str, Any]:
        result = await runtime.preferences.update_adult_mode(update)
        await runtime.database.audit(
            "windows-user",
            "preferences.adult_mode_updated",
            "adult-mode",
            {
                "enabled": update.enabled,
                "age_attested_18_plus": update.age_attested_18_plus,
                "consent_accepted": update.consent_accepted,
                "scope": "conversation-only",
            },
        )
        await runtime.events.broadcast(
            {"type": "preferences.updated", "payload": result}
        )
        return result

    @app.post("/api/v1/runtime/prepare-shutdown")
    async def prepare_shutdown() -> dict[str, Any]:
        return await runtime.prepare_shutdown()

    @app.post("/api/v1/runtime/ensure-active")
    async def ensure_active() -> dict[str, Any]:
        result = await runtime.ensure_active()
        if not result["active"]:
            raise HTTPException(
                status_code=503,
                detail={"message": "Ren Core could not resume", **result},
            )
        return result

    @app.get("/api/v1/capabilities")
    async def capabilities() -> dict[str, Any]:
        memory_status = await runtime.memory.statistics()
        curator_status = await runtime.curator.status()
        sandbox_status = await runtime.tools.workspace.sandbox_status()
        proactive_status, research_status, integration_status, codex_status, capability_status, telegram_status = await asyncio.gather(
            runtime.proactive.status(),
            runtime.research.status(),
            runtime.integrations.status(),
            runtime.codex.status(),
            runtime.capabilities.status(),
            runtime.telegram.status(),
        )
        return {
            "shell_connected": runtime.events.connected_tool_shells > 0,
            "permissions": {
                "mode": "full_control" if runtime.permissions.full_control else "guarded",
                "both_agents_have_control_tools": runtime.permissions.full_control,
                "interactive_approvals": not runtime.permissions.full_control,
            },
            "experience": runtime.preferences.status(),
            "locale": {
                "language": runtime.settings.language,
                "region": runtime.settings.region,
                "timezone": runtime.settings.timezone,
                "currency": runtime.settings.currency,
            },
            "browser": runtime.tools.browser.status,
            "screen": {
                "capture_available": runtime.events.connected_tool_shells > 0,
                "default_display": "virtual",
                "presence_vision": runtime.tools.vision_ready(AgentRole.PRESENCE),
                "operator_vision": runtime.tools.vision_ready(AgentRole.OPERATOR),
            },
            "web_research": {
                "available": True,
                "providers": ["DuckDuckGo HTML", "Bing HTML"],
                "adaptive_extractor": "Scrapling Fetcher",
            },
            "continuous_research": research_status,
            "timers": {"available": True, "persistent": True, "absolute_scheduling": True},
            "telegram": telegram_status,
            "memory": {**memory_status, "curator": curator_status},
            "proactive_intelligence": {
                **proactive_status,
                "signal_fusion": True,
                "cross_source_correlation": True,
                "autonomous_investigation_rules": True,
                "scenario_simulation": True,
                "physical_threat_detection": False,
            },
            "integrations": integration_status,
            "codex_cli": codex_status,
            "local_capabilities": capability_status,
            "avatar": {
                "transparent_2d": True,
                "form": "fixed-half-body",
                "position": "primary-bottom-right",
                "layering": "intact-portrait-connected-deformation-mesh",
                "audio_lip_sync": "continuous-coarticulated-pcm-mouth-deformation",
                "eye_tracking": "frame-synchronized-local-uv-warp",
                "blinking": "procedural-connected-mesh-deformation",
                "pointer_attention": "gaze-hold-plus-whole-portrait-attention",
                "hair_physics": "independent-spring-connected-mesh-fields",
                "accessory_physics": ["ponytail", "earrings", "sleeve-ornaments"],
                "facial_deformation": ["eyelids", "brows", "cheeks", "mouth"],
                "idle_motion": True,
                "speaking_motion": True,
                "expressions": [
                    "think", "nod", "explain", "surprised", "shy",
                    "frustrated", "confused", "happy",
                ],
                "emotion_source": "xiaozhi-llm-and-tts-events",
                "locomotion": "disabled",
                "window_dragging": False,
                "hair_pull_reactions": False,
                "symbolic_reaction_glyphs": False,
                "visibility_hotkey": "F10",
                "offscreen_voice_mode": True,
                "autonomous_motion": False,
                "recording_visible": True,
                "pointing": "gaze-plus-multi-monitor-annotation",
                "annotation_shapes": [
                    "rectangle", "circle", "arrow", "underline", "label", "spotlight",
                    "callout", "crosshair", "freehand", "number",
                ],
                "annotation_scenes": True,
                "annotation_animation": ["none", "pulse", "draw"],
            },
            "system": {
                "specifications": True,
                "task_manager_snapshot": True,
                "real_pointer_control": True,
                "personal_browser_tabs": "explicit-user-opt-in-only",
            },
            "workspace": {
                "managed_artifacts": True,
                "path": str(runtime.tools.workspace.root),
                "docker_sandbox": sandbox_status,
            },
        }

    @app.post("/api/v1/agents/{role}/pair")
    async def pair(role: AgentRole) -> dict[str, Any]:
        try:
            return await runtime.xiaozhi.begin_pairing(role)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/api/v1/agents/{role}/connect")
    async def connect(role: AgentRole) -> dict[str, Any]:
        try:
            status = await runtime.xiaozhi.connect(role)
            if role is AgentRole.OPERATOR:
                runtime.jobs.wake()
            return status
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/api/v1/agents/{role}/disconnect")
    async def disconnect(role: AgentRole) -> dict[str, Any]:
        await runtime.xiaozhi.disconnect(role)
        return runtime.xiaozhi.status(role)

    @app.post("/api/v1/agents/{role}/listen/{action}")
    async def set_listening(
        role: AgentRole, action: str, realtime: bool = Query(False)
    ) -> dict[str, Any]:
        if action not in {"start", "stop"}:
            raise HTTPException(status_code=400, detail="Action must be start or stop")
        try:
            await runtime.xiaozhi.set_listening(
                role, action == "start", realtime=realtime
            )
        except Exception as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"role": role.value, "listening": action == "start"}

    @app.post("/api/v1/agents/{role}/interrupt")
    async def interrupt(role: AgentRole) -> dict[str, Any]:
        try:
            await runtime.xiaozhi.interrupt(role)
        except Exception as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return runtime.xiaozhi.status(role)

    @app.post("/api/v1/agents/{role}/reset")
    async def reset_agent(
        role: AgentRole, confirm: bool = Query(False)
    ) -> dict[str, Any]:
        if not confirm:
            raise HTTPException(
                status_code=409,
                detail="Reset creates a new device and requires a new six-digit code",
            )
        return await runtime.xiaozhi.reset(role)

    @app.post("/api/v1/jobs")
    async def create_job(create: JobCreate) -> dict[str, Any]:
        return (await runtime.jobs.create(create)).model_dump(mode="json")

    @app.get("/api/v1/jobs")
    async def list_jobs(limit: int = Query(50, ge=1, le=200)) -> list[dict[str, Any]]:
        return [job.model_dump(mode="json") for job in await runtime.jobs.list(limit)]

    @app.get("/api/v1/jobs/{job_id}")
    async def get_job(job_id: str) -> dict[str, Any]:
        context = await runtime.jobs.context(job_id)
        if context is None:
            raise HTTPException(status_code=404, detail="Job not found")
        return context

    @app.post("/api/v1/jobs/{job_id}/cancel")
    async def cancel_job(job_id: str) -> dict[str, Any]:
        try:
            return (await runtime.jobs.cancel(job_id)).model_dump(mode="json")
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Job not found") from exc

    @app.post("/api/v1/approvals/{approval_id}")
    async def decide_approval(
        approval_id: str, decision: ApprovalDecision
    ) -> dict[str, Any]:
        result = await runtime.jobs.decide_approval(
            approval_id, decision.approved, decision.decided_by
        )
        if result is None:
            raise HTTPException(status_code=404, detail="Pending approval not found")
        return result

    @app.get("/api/v1/approvals")
    async def pending_approvals() -> list[dict[str, Any]]:
        return await runtime.jobs.pending_approvals()

    @app.post("/api/v1/timers")
    async def create_timer(create: TimerCreate) -> dict[str, Any]:
        return (await runtime.timers.create(create)).model_dump(mode="json")

    @app.get("/api/v1/timers")
    async def list_timers(
        include_inactive: bool = Query(False),
        limit: int = Query(50, ge=1, le=200),
    ) -> list[dict[str, Any]]:
        return [
            timer.model_dump(mode="json")
            for timer in await runtime.timers.list(
                include_inactive=include_inactive, limit=limit
            )
        ]

    @app.post("/api/v1/timers/{timer_id}/cancel")
    async def cancel_timer(timer_id: str) -> dict[str, Any]:
        try:
            return (
                await runtime.timers.cancel(timer_id, actor="windows-user")
            ).model_dump(mode="json")
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Timer not found") from exc

    @app.post("/api/v1/memories")
    async def add_memory(create: MemoryCreate) -> dict[str, Any]:
        return (await runtime.memory.add(create, actor="user")).model_dump(mode="json")

    @app.get("/api/v1/memories")
    async def search_memories(
        q: str = "", limit: int = Query(20, ge=1, le=100)
    ) -> list[dict[str, Any]]:
        return [
            memory.model_dump(mode="json")
            for memory in await runtime.memory.search(
                q, limit=limit, include_unconfirmed=True
            )
        ]

    @app.get("/api/v1/memories/context")
    async def memory_context(
        q: str = "",
        limit: int = Query(8, ge=1, le=24),
        max_chars: int = Query(12000, ge=2000, le=30000),
    ) -> dict[str, Any]:
        return await runtime.memory.context(q, limit=limit, max_chars=max_chars)

    @app.get("/api/v1/memories/profile")
    async def memory_profile(
        limit: int = Query(50, ge=1, le=100),
    ) -> dict[str, Any]:
        return await runtime.memory.profile(limit)

    @app.get("/api/v1/memories/timeline")
    async def memory_timeline(
        q: str = "", limit: int = Query(30, ge=1, le=100)
    ) -> dict[str, Any]:
        return await runtime.memory.timeline(q, limit=limit)

    @app.patch("/api/v1/memories/{memory_id}")
    async def update_memory(memory_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        memory = await runtime.memory.update(memory_id, updates, actor="user")
        if memory is None:
            raise HTTPException(status_code=404, detail="Memory not found")
        return memory.model_dump(mode="json")

    @app.delete("/api/v1/memories/{memory_id}")
    async def forget_memory(memory_id: str) -> dict[str, bool]:
        if not await runtime.memory.forget(memory_id, actor="user"):
            raise HTTPException(status_code=404, detail="Memory not found")
        return {"forgotten": True}

    @app.get("/api/v1/memories/{memory_id}/history")
    async def memory_history(memory_id: str) -> dict[str, Any]:
        if await runtime.memory.get(memory_id) is None:
            raise HTTPException(status_code=404, detail="Memory not found")
        return {
            "memory_id": memory_id,
            "revisions": await runtime.memory.history(memory_id),
            "lineage": await runtime.memory.lineage(memory_id),
        }

    @app.post("/api/v1/memories/{memory_id}/restore")
    async def restore_memory(memory_id: str, request: dict[str, Any]) -> dict[str, Any]:
        raw_revision = request.get("revision_id")
        if raw_revision is None:
            raise HTTPException(
                status_code=400, detail="revision_id is required"
            )
        try:
            revision_id = int(raw_revision)
        except (TypeError, ValueError) as exc:
            raise HTTPException(
                status_code=400, detail="revision_id must be an integer"
            ) from exc
        try:
            restored = await runtime.memory.restore(
                memory_id,
                revision_id,
                actor="windows-user",
                reason=str(request.get("reason", "")),
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Memory revision not found") from exc
        return restored.model_dump(mode="json")

    @app.post("/api/v1/memories/{memory_id}/feedback")
    async def memory_feedback(memory_id: str, request: dict[str, Any]) -> dict[str, Any]:
        try:
            return await runtime.memory.feedback(
                memory_id,
                helpful=bool(request.get("helpful", True)),
                actor="windows-user",
                note=str(request.get("note", "")),
                correction=str(request.get("correction") or "") or None,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Memory not found") from exc

    @app.get("/api/v1/memories-export")
    async def export_memories() -> list[dict[str, Any]]:
        return await runtime.memory.export()

    @app.get("/api/v1/proactive/status")
    async def proactive_status() -> dict[str, Any]:
        return await runtime.proactive.status()

    @app.get("/api/v1/profile")
    async def profile_entries(category: str = "") -> dict[str, Any]:
        return await runtime.profile.list(category)

    @app.put("/api/v1/profile")
    async def profile_set(update: ProfileEntryUpdate) -> dict[str, Any]:
        return await runtime.profile.set(
            update.category, update.key, update.value,
            aliases=update.aliases, actor="user-api", confirmed=update.confirmed,
            expires_at=update.expires_at.isoformat() if update.expires_at else None,
        )

    @app.delete("/api/v1/profile/{category}/{key}")
    async def profile_remove(category: str, key: str) -> dict[str, Any]:
        return {"removed": await runtime.profile.remove(category, key, actor="user-api")}

    @app.get("/api/v1/speech/diagnostics")
    async def speech_diagnostics() -> dict[str, Any]:
        return await runtime.profile.speech_diagnostics()

    @app.post("/api/v1/speech/evaluate")
    async def speech_evaluate(corpus: list[dict[str, Any]]) -> dict[str, Any]:
        return evaluate_corpus(corpus)

    @app.get("/api/v1/research/status")
    async def research_status() -> dict[str, Any]:
        return await runtime.research.status()

    @app.get("/api/v1/research/topics")
    async def research_topics(
        include_disabled: bool = Query(False),
    ) -> list[dict[str, Any]]:
        return await runtime.research.list_topics(
            include_disabled=include_disabled
        )

    @app.post("/api/v1/research/topics")
    async def add_research_topic(request: dict[str, Any]) -> dict[str, Any]:
        try:
            return await runtime.research.add_topic(
                str(request["query"]),
                name=str(request.get("name", "")),
                priority=int(request.get("priority", 50)),
                cadence_minutes=(
                    int(request["cadence_minutes"])
                    if request.get("cadence_minutes") is not None
                    else None
                ),
                actor="windows-user",
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/v1/research/topics/{topic_id}")
    async def remove_research_topic(topic_id: str) -> dict[str, bool]:
        if not await runtime.research.remove_topic(topic_id, actor="windows-user"):
            raise HTTPException(status_code=404, detail="Research topic not found")
        return {"removed": True}

    @app.get("/api/v1/research/findings")
    async def research_findings(
        query: str = "",
        topic_id: str = "",
        limit: int = Query(10, ge=1, le=50),
    ) -> list[dict[str, Any]]:
        return await runtime.research.latest(
            query=query, topic_id=topic_id, limit=limit
        )

    @app.get("/api/v1/research/briefing")
    async def research_briefing() -> dict[str, Any]:
        return await runtime.research.briefing()

    @app.post("/api/v1/proactive/signals")
    async def ingest_signal(create: SignalCreate) -> dict[str, Any]:
        return await runtime.proactive.ingest(create)

    @app.get("/api/v1/proactive/signals")
    async def list_signals(
        source: str = "", limit: int = Query(50, ge=1, le=200)
    ) -> list[dict[str, Any]]:
        return await runtime.proactive.list_signals(source=source, limit=limit)

    @app.post("/api/v1/proactive/monitors")
    async def create_monitor(create: MonitorCreate) -> dict[str, Any]:
        return await runtime.proactive.create_monitor(create)

    @app.get("/api/v1/proactive/monitors")
    async def list_monitors() -> list[dict[str, Any]]:
        return await runtime.proactive.list_monitors()

    @app.delete("/api/v1/proactive/monitors/{monitor_id}")
    async def delete_monitor(monitor_id: str) -> dict[str, bool]:
        if not await runtime.proactive.delete_monitor(monitor_id):
            raise HTTPException(status_code=404, detail="Monitor not found")
        return {"deleted": True}

    @app.get("/api/v1/proactive/alerts")
    async def list_alerts(
        include_acknowledged: bool = Query(False),
        limit: int = Query(50, ge=1, le=200),
    ) -> list[dict[str, Any]]:
        return await runtime.proactive.list_alerts(
            include_acknowledged=include_acknowledged, limit=limit
        )

    @app.post("/api/v1/proactive/alerts/{alert_id}/acknowledge")
    async def acknowledge_alert(alert_id: str) -> dict[str, Any]:
        alert = await runtime.proactive.acknowledge(alert_id)
        if alert is None:
            raise HTTPException(status_code=404, detail="Alert not found")
        return alert

    @app.get("/api/v1/proactive/correlations")
    async def correlations(
        minutes: int = Query(60, ge=1, le=1440),
        limit: int = Query(200, ge=1, le=1000),
    ) -> dict[str, Any]:
        return await runtime.proactive.correlate(minutes=minutes, limit=limit)

    @app.post("/api/v1/proactive/simulate")
    async def simulate(request: dict[str, Any]) -> dict[str, Any]:
        try:
            samples = int(request.get("samples") or 10000)
            seed = int(request.get("seed") or 42)
        except (TypeError, ValueError) as exc:
            raise HTTPException(
                status_code=400, detail="samples and seed must be integers"
            ) from exc
        return runtime.proactive.simulate(
            list(request.get("scenarios") or []),
            samples=samples,
            seed=seed,
        )

    @app.get("/api/v1/integrations")
    async def integrations() -> dict[str, Any]:
        return await runtime.integrations.status()

    @app.put("/api/v1/integrations/gmail")
    async def configure_gmail(create: GmailConfiguration) -> dict[str, Any]:
        try:
            return await runtime.integrations.gmail.configure(create)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/api/v1/integrations/gmail/test")
    async def test_gmail() -> dict[str, Any]:
        try:
            return await runtime.integrations.gmail.test()
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/api/v1/integrations/gmail/poll")
    async def poll_gmail() -> dict[str, Any]:
        try:
            return await runtime.integrations.gmail.poll_now()
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/api/v1/integrations/gmail/send")
    async def send_gmail(request: dict[str, Any]) -> dict[str, Any]:
        try:
            return await runtime.integrations.gmail.send(
                str(request.get("to") or ""),
                str(request.get("subject") or ""),
                str(request.get("body") or ""),
            )
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.delete("/api/v1/integrations/gmail")
    async def disconnect_gmail() -> dict[str, bool]:
        await runtime.integrations.gmail.disconnect()
        return {"disconnected": True}

    @app.put("/api/v1/integrations/whatsapp")
    async def configure_whatsapp(create: WhatsAppConfiguration) -> dict[str, Any]:
        try:
            return await runtime.integrations.whatsapp.configure(create)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/api/v1/integrations/whatsapp/poll")
    async def poll_whatsapp() -> dict[str, Any]:
        try:
            return await runtime.integrations.whatsapp.poll_now()
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/api/v1/integrations/whatsapp/send")
    async def send_whatsapp(request: dict[str, Any]) -> dict[str, Any]:
        try:
            return await runtime.integrations.whatsapp.send(
                str(request.get("to") or ""), str(request.get("text") or "")
            )
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.delete("/api/v1/integrations/whatsapp")
    async def disconnect_whatsapp() -> dict[str, bool]:
        await runtime.integrations.whatsapp.disconnect()
        return {"disconnected": True}

    @app.get("/api/v1/codex/status")
    async def codex_status() -> dict[str, Any]:
        return await runtime.codex.status()

    @app.get("/api/v1/codex/self-edit/runs")
    async def codex_self_edit_runs(
        limit: int = Query(default=20, ge=1, le=100),
    ) -> dict[str, Any]:
        return await runtime.codex.list_runs(limit)

    @app.post("/api/v1/codex/run")
    async def run_codex(request: dict[str, Any]) -> dict[str, Any]:
        try:
            return await runtime.codex.run(
                str(request.get("prompt") or ""),
                target=str(request.get("target") or "workspace"),
                path=str(request.get("path") or ""),
                timeout_seconds=int(request.get("timeout_seconds") or 900),
            )
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.get("/api/v1/screen/context")
    async def screen_context(
        include_elements: bool = Query(False)
    ) -> dict[str, Any]:
        """Read-only semantic diagnostics through the connected Windows shell."""
        try:
            return await runtime.events.request_shell(
                "ren.screen.context", {"include_elements": include_elements}
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.get("/api/v1/screen/activity")
    async def screen_activity(
        limit: int = Query(default=20, ge=1, le=120),
    ) -> dict[str, Any]:
        """Read the volatile, non-persisted rolling desktop activity context."""
        return runtime.events.desktop_activity(limit)

    @app.get("/api/v1/screen/capture-diagnostics")
    async def screen_capture_diagnostics() -> dict[str, Any]:
        """Capture both monitors and return geometry without exposing image data."""
        try:
            capture = await runtime.events.request_shell(
                "ren.screen.capture", {"display": "virtual"}
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        capture.pop("jpeg_base64", None)
        return capture

    @app.get("/api/v1/agy/status")
    async def agy_status() -> dict[str, Any]:
        return await runtime.agy.status()

    @app.get("/api/v1/company/status")
    async def company_status() -> dict[str, Any]:
        return await runtime.company.status()

    @app.get("/api/v1/company/consensus")
    async def company_consensus() -> dict[str, Any]:
        return await runtime.company.read_consensus()

    @app.post("/api/v1/company/steer")
    async def company_steer(request: dict[str, Any]) -> dict[str, Any]:
        return await runtime.company.steer(str(request.get("next_action", "")))

    @app.get("/api/v1/company/projects")
    async def company_projects() -> list[dict[str, Any]]:
        return await runtime.company.list_projects()

    @app.post("/api/v1/company/projects")
    async def company_project_add(request: dict[str, Any]) -> dict[str, Any]:
        try:
            return await runtime.company.add_project(
                str(request["root"]),
                str(request.get("name", "")),
                str(request.get("verify_command", "")),
                bool(request.get("enabled", True)),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/v1/company/projects/{project_id}")
    async def company_project_remove(project_id: str) -> dict[str, Any]:
        try:
            return await runtime.company.remove_project(project_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/v1/company/run-cycle")
    async def company_run_cycle(request: dict[str, Any]) -> dict[str, Any]:
        return await runtime.company.run_cycle_now(
            kind=str(request.get("kind", "auto")),
            project_id=str(request.get("project_id", "")),
            mission=str(request.get("mission", "")),
            reason="api",
        )

    @app.get("/api/v1/graph/status")
    async def graph_status() -> dict[str, Any]:
        return await runtime.graph.status()

    @app.post("/api/v1/graph/query")
    async def graph_query(request: dict[str, Any]) -> dict[str, Any]:
        return await runtime.graph.query(
            query_str=str(request.get("query", "")),
            node_types=request.get("node_types"),
            limit=int(request.get("limit", 8)),
            depth=int(request.get("depth", 1)),
        )

    @app.post("/api/v1/graph/plant")
    async def graph_plant(request: dict[str, Any]) -> dict[str, Any]:
        return await runtime.graph.plant_node(
            node_id=str(request.get("id") or ""),
            label=str(request.get("label") or ""),
            node_type=str(request.get("node_type") or "concept"),
            properties=request.get("properties") or {},
            source_role=str(request.get("source_role") or "api"),
        )

    @app.get("/api/v1/graph/neighborhood/{node_id}")
    async def graph_neighborhood(node_id: str, depth: int = 1) -> dict[str, Any]:
        return await runtime.graph.get_neighborhood(node_id=node_id, depth=depth)

    @app.get("/api/v1/graph/lessons")
    async def graph_lessons_get(topic: str = "", outcome: str | None = None, limit: int = 10) -> list[dict[str, Any]]:
        return await runtime.graph.query_lessons(topic=topic, outcome=outcome, limit=limit)

    @app.post("/api/v1/graph/lessons")
    async def graph_lessons_record(request: dict[str, Any]) -> dict[str, Any]:
        return await runtime.graph.record_lesson(
            topic=str(request.get("topic", "general")),
            outcome=str(request.get("outcome", "useful")),
            note=str(request.get("note", "")),
            context=request.get("context"),
            source_role=str(request.get("source_role", "api")),
        )

    @app.post("/api/v1/graph/extract")
    async def graph_extract(request: dict[str, Any]) -> dict[str, Any]:
        target_path = str(request.get("target_path", ""))
        return await runtime.graph.extract_codebase(target_path)

    @app.get("/api/v1/graph/view")
    async def graph_view() -> Any:
        from fastapi.responses import HTMLResponse
        status = await runtime.graph.status()
        html_path = Path(status["graph_html_path"])
        if html_path.exists():
            return HTMLResponse(content=html_path.read_text(encoding="utf-8"))
        return HTMLResponse(content="<h1>Graph visualizer not ready yet.</h1>")

    @app.websocket("/ws/shell")
    async def shell_socket(websocket: WebSocket) -> None:
        key = await runtime.events.attach(websocket)
        try:
            while True:
                message = await websocket.receive_json()
                await runtime.events.receive(key, message)
        except WebSocketDisconnect:
            pass
        finally:
            await runtime.events.detach(key)

    @app.websocket("/ws/audio/{role}")
    async def audio_socket(websocket: WebSocket, role: AgentRole) -> None:
        await websocket.accept()
        queue = runtime.xiaozhi.subscribe_audio(role)

        async def receive_audio() -> None:
            while True:
                incoming = await websocket.receive()
                if incoming.get("type") == "websocket.disconnect":
                    return
                frame = incoming.get("bytes")
                if frame is not None:
                    try:
                        await runtime.xiaozhi.send_audio(role, frame)
                    except Exception:
                        pass
                    continue
                text = incoming.get("text")
                if text:
                    try:
                        control = json.loads(text)
                    except (TypeError, json.JSONDecodeError):
                        continue
                    if control.get("type") == "local.wake":
                        runtime.xiaozhi.authorize_local_wake(
                            role, str(control.get("keyword") or "Ren")
                        )

        async def send_audio() -> None:
            while True:
                await websocket.send_bytes(await queue.get())

        tasks = [asyncio.create_task(receive_audio()), asyncio.create_task(send_audio())]
        try:
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
            for task in pending:
                task.cancel()
        except (WebSocketDisconnect, RuntimeError, ConnectionClosed):
            pass
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            runtime.xiaozhi.unsubscribe_audio(role, queue)

    return app
