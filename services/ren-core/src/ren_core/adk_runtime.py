from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import Field

from .models import JobRecord


@dataclass(frozen=True, slots=True)
class AdkStatus:
    available: bool
    version: str | None
    mode: str
    detail: str


class AdkRuntime:
    """Capability boundary for Google ADK.

    The XiaoZhi agents are external voice sessions rather than normal ADK model
    providers. Ren therefore uses ADK as a workflow/session runtime and keeps
    all privileged transitions in JobDirector. No Gemini model is created.
    """

    def __init__(self) -> None:
        self.status = self._probe()

    async def dispatch_external(
        self,
        job: JobRecord,
        callback: Callable[[JobRecord], Awaitable[bool]],
    ) -> bool:
        """Run the policy-gate and external XiaoZhi dispatch as an ADK workflow."""
        if not self.status.available:
            return await callback(job)

        from google.adk.agents import BaseAgent, SequentialAgent
        from google.adk.agents.invocation_context import InvocationContext
        from google.adk.events import Event
        from google.adk.runners import Runner
        from google.adk.sessions import InMemorySessionService
        from google.genai import types

        class PolicyGateAgent(BaseAgent):
            target_job: JobRecord = Field(exclude=True)

            async def _run_async_impl(self, ctx: InvocationContext):
                allowed = bool(self.target_job.goal.strip())
                yield Event(
                    invocation_id=ctx.invocation_id,
                    author=self.name,
                    output={"policy_allowed": allowed},
                )

        class XiaoZhiDispatchAgent(BaseAgent):
            target_job: JobRecord = Field(exclude=True)
            dispatch_callback: Callable[[JobRecord], Awaitable[bool]] = Field(
                exclude=True
            )

            async def _run_async_impl(self, ctx: InvocationContext):
                accepted = await self.dispatch_callback(self.target_job)
                yield Event(
                    invocation_id=ctx.invocation_id,
                    author=self.name,
                    output={"accepted": accepted},
                )

        workflow = SequentialAgent(
            name="ren_operator_workflow",
            description="Validate and dispatch a durable Ren job to XiaoZhi Operator",
            sub_agents=[
                PolicyGateAgent(name="policy_gate", target_job=job),
                XiaoZhiDispatchAgent(
                    name="xiaozhi_operator_dispatch",
                    target_job=job,
                    dispatch_callback=callback,
                ),
            ],
        )
        sessions = InMemorySessionService()
        await sessions.create_session(
            app_name="ren_director",
            user_id="local-user",
            session_id=job.id,
            state={"job_id": job.id, "goal": job.goal},
        )
        runner = Runner(
            app_name="ren_director",
            agent=workflow,
            session_service=sessions,
        )
        accepted = False
        try:
            async for event in runner.run_async(
                user_id="local-user",
                session_id=job.id,
                new_message=types.Content(
                    role="user",
                    parts=[types.Part(text=f"Dispatch durable job {job.id}")],
                ),
            ):
                if isinstance(event.output, dict) and "accepted" in event.output:
                    accepted = bool(event.output["accepted"])
        finally:
            await runner.close()
        return accepted

    @staticmethod
    def _probe() -> AdkStatus:
        try:
            import importlib.metadata

            import google.adk  # noqa: F401

            version = importlib.metadata.version("google-adk")
            return AdkStatus(
                True,
                version,
                "external-agent-workflow",
                "ADK runtime available; XiaoZhi adapters remain external nodes",
            )
        except Exception as exc:
            return AdkStatus(
                False,
                None,
                "deterministic-fallback",
                f"ADK unavailable: {exc}",
            )
