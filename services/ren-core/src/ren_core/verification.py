from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

if TYPE_CHECKING:
    from .workspace import WorkspaceService


class WorkspaceSuccessCheck(BaseModel):
    """A declared, deterministic artifact check; never a model verdict."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["workspace_text"] = "workspace_text"
    path: str = Field(min_length=1, max_length=2048)
    contains: str | None = Field(default=None, min_length=1, max_length=4000)
    min_chars: int = Field(default=1, ge=0, le=500_000)


def parse_success_checks(value: Any) -> list[WorkspaceSuccessCheck]:
    checks = TypeAdapter(list[WorkspaceSuccessCheck]).validate_python(value)
    if len(checks) > 16:
        raise ValueError("At most 16 success checks are allowed")
    return checks


async def verify_workspace_checks(
    workspace: WorkspaceService, checks: list[WorkspaceSuccessCheck],
) -> dict[str, Any]:
    """Read artifacts through existing path confinement; retain no file contents."""
    outcomes = []
    for check in checks:
        try:
            artifact = await workspace.read_text(check.path, max_chars=500_000)
            text = artifact["text"]
            passed = (
                not artifact["truncated"]
                and len(text) >= check.min_chars
                and (check.contains is None or check.contains in text)
            )
            reason = "matched" if passed else "content_mismatch_or_truncated"
        except (OSError, ValueError) as exc:
            passed = False
            reason = type(exc).__name__
        outcomes.append({"kind": check.kind, "path": check.path,
                         "passed": passed, "reason": reason})
    return {"status": "passed" if outcomes and all(x["passed"] for x in outcomes)
            else "failed", "scope": "declared_workspace_checks", "checks": outcomes}
