from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from websockets.exceptions import ConnectionClosed

from .adk_runtime import AdkRuntime
from .config import Settings, load_settings
from .database import Database
from .events import EventHub
from .jobs import JobDirector
from .memory import MemoryStore
from .models import (
    AgentRole,
    ApprovalDecision,
    JobCreate,
    MemoryCreate,
    TimerCreate,
)
from .permissions import PermissionEngine
from .preferences import AdultModeUpdate, PreferenceStore
from .timers import TimerService
from .tools import RenToolRouter
from .xiaozhi import XiaoZhiManager


class Runtime:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.database = Database(settings.database_path)
        self.events = EventHub()
        self.memory = MemoryStore(self.database)
        self.jobs = JobDirector(self.database, self.events)
        self.timers = TimerService(self.database, self.events)
        self.permissions = PermissionEngine(settings.permissions)
        self.preferences = PreferenceStore(
            settings.data_dir / "preferences.dat", settings.adult_mode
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
        )
        self.xiaozhi = XiaoZhiManager(settings, self.events, self.tools)
        self.xiaozhi.set_conversation_observer(self._record_conversation_event)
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
        self.timers.set_notifier(self.xiaozhi.notify_timer)
        self.xiaozhi.set_operator_ready_callback(self.jobs.wake)
        self.xiaozhi.set_operator_disconnect_callback(
            self.jobs.operator_disconnected
        )
        self.events.set_tool_shell_ready_callback(self.jobs.wake)

    @property
    def active(self) -> bool:
        """Whether the long-lived runtime services are ready for a Shell."""

        return not self._prepared_shutdown

    async def _record_and_notify_job_result(self, job: Any) -> None:
        try:
            await self.memory.record_task_outcome(
                job_id=job.id,
                goal=job.goal,
                state=job.state.value,
                progress=job.progress,
                result=job.result,
                error=job.error,
                source=job.source,
            )
        except Exception as exc:
            await self.database.audit(
                "memory-growth",
                "memory.task_learning_failed",
                job.id,
                {"error": str(exc), "state": job.state.value},
            )
        # Result delivery remains guaranteed even if optional learning fails.
        await self.xiaozhi.notify_job_result(job)

    async def start(self) -> None:
        await self.database.initialize()
        await self.preferences.initialize()
        await self.memory.start_session(metadata={"source": "ren-core"})
        if self.permissions.full_control:
            await self.jobs.release_approval_holds()
        await self.xiaozhi.start()
        await self.timers.start()
        await self.jobs.start()
        self._memory_maintenance_task = asyncio.create_task(
            self._maintain_memory(), name="ren-memory-maintenance"
        )

    async def stop(self) -> None:
        await self.prepare_shutdown()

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
                self.jobs.stop(),
                self.timers.stop(),
                self.xiaozhi.stop(),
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
                await self.tools.close()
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
                if self.permissions.full_control:
                    await self.jobs.release_approval_holds()
                await self.xiaozhi.start()
                await self.timers.start()
                await self.jobs.start()
                self._memory_maintenance_task = asyncio.create_task(
                    self._maintain_memory(), name="ren-memory-maintenance"
                )
                self._presence_user_text = ""
                self._presence_assistant_parts.clear()
                self._prepared_shutdown = False
            except Exception as exc:
                errors.append(str(exc))
                await asyncio.gather(
                    self.jobs.stop(),
                    self.timers.stop(),
                    self.xiaozhi.stop(),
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
        await self.memory.record_exchange(
            user_text,
            assistant_text,
            source="xiaozhi:presence",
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
        sandbox_status = await runtime.tools.workspace.sandbox_status()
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
            "timers": {"available": True, "persistent": True},
            "memory": memory_status,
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
                ],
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
        try:
            restored = await runtime.memory.restore(
                memory_id,
                int(request["revision_id"]),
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
                frame = await websocket.receive_bytes()
                await runtime.xiaozhi.send_audio(role, frame)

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
            runtime.xiaozhi.unsubscribe_audio(role, queue)

    return app
