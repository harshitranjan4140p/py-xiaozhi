from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


def utc_now() -> datetime:
    return datetime.now(UTC)


class AgentRole(StrEnum):
    PRESENCE = "presence"
    OPERATOR = "operator"


class AgentState(StrEnum):
    UNPAIRED = "unpaired"
    WAITING_FOR_CODE = "waiting_for_code"
    PAIRING = "pairing"
    PAIRED = "paired"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    ERROR = "error"


class JobState(StrEnum):
    CAPTURED = "captured"
    CLARIFYING = "clarifying"
    QUEUED = "queued"
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    VERIFYING = "verifying"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class TimerState(StrEnum):
    ACTIVE = "active"
    FIRED = "fired"
    CANCELLED = "cancelled"


class PermissionClass(StrEnum):
    READ = "read"
    VISUAL = "visual"
    REVERSIBLE = "reversible"
    EXTERNAL = "external"


class MemoryKind(StrEnum):
    CORE = "core"
    RELATIONSHIP = "relationship"
    EPISODIC = "episodic"
    SEMANTIC = "semantic"
    COMMITMENT = "commitment"
    OPERATIONAL = "operational"
    BOUNDARY = "boundary"


class MemoryTier(StrEnum):
    """The retention horizon of a memory, independent of its subject kind."""

    SHORT = "short"
    MEDIUM = "medium"
    LONG = "long"


class MemoryScope(StrEnum):
    """Semantic view used to assemble focused context without changing retention."""

    PROFILE = "profile"
    KNOWLEDGE = "knowledge"
    EPISODE = "episode"
    PROCEDURE = "procedure"
    COMMITMENT = "commitment"


class JobCreate(BaseModel):
    goal: str = Field(min_length=1, max_length=4000)
    constraints: list[str] = Field(default_factory=list)
    source: str = "presence"
    priority: int = Field(default=50, ge=0, le=100)
    context: dict[str, Any] = Field(default_factory=dict)


class JobRecord(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    goal: str
    constraints: list[str] = Field(default_factory=list)
    source: str = "presence"
    priority: int = 50
    state: JobState = JobState.CAPTURED
    progress: str = ""
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class TimerCreate(BaseModel):
    label: str = Field(default="Timer", min_length=1, max_length=200)
    duration_seconds: int = Field(ge=1, le=604800)
    source: str = "presence"


class TimerRecord(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    label: str
    source: str = "presence"
    state: TimerState = TimerState.ACTIVE
    due_at: datetime
    created_at: datetime = Field(default_factory=utc_now)
    fired_at: datetime | None = None
    cancelled_at: datetime | None = None


class ApprovalRequest(BaseModel):
    job_id: str
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    permission_class: PermissionClass
    reason: str
    target_process: str | None = None
    target_window: str | None = None
    expires_in_seconds: int = Field(default=120, ge=15, le=600)


class ApprovalDecision(BaseModel):
    approved: bool
    decided_by: str = "user"


class MemoryCreate(BaseModel):
    kind: MemoryKind
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=12000)
    source: str = "conversation"
    confidence: float = Field(default=0.8, ge=0, le=1)
    sensitivity: int = Field(default=0, ge=0, le=3)
    tags: list[str] = Field(default_factory=list)
    expires_at: datetime | None = None
    confirmed: bool = False
    tier: MemoryTier | None = None
    session_id: str | None = Field(default=None, max_length=100)
    importance: float | None = Field(default=None, ge=0, le=1)
    metadata: dict[str, Any] = Field(default_factory=dict)


class MemoryRecord(MemoryCreate):
    tier: MemoryTier = MemoryTier.LONG
    importance: float = Field(default=0.5, ge=0, le=1)
    id: str = Field(default_factory=lambda: str(uuid4()))
    status: str = "active"
    access_count: int = Field(default=0, ge=0)
    last_accessed_at: datetime | None = None
    last_confirmed_at: datetime | None = None
    protected: bool = False
    supersedes_id: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class OverlayCommand(BaseModel):
    action: str
    shape: str = "rectangle"
    x: float = 0
    y: float = 0
    width: float = 0
    height: float = 0
    label: str = ""
    color: str = "#66D9FF"
    ttl_seconds: int = Field(default=8, ge=1, le=300)
    dim_background: bool = False
