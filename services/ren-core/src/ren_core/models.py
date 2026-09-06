from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, model_validator
from .verification import WorkspaceSuccessCheck


def utc_now() -> datetime:
    return datetime.now(UTC)


class AgentRole(StrEnum):
    PRESENCE = "presence"
    OPERATOR = "operator"
    MEMORY = "memory"
    RESEARCH = "research"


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


class SignalSeverity(StrEnum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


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
    success_checks: list[WorkspaceSuccessCheck] = Field(default_factory=list, max_length=16)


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
    duration_seconds: int | None = Field(default=None, ge=1, le=604800)
    due_at: datetime | None = None
    source: str = "presence"

    @model_validator(mode="after")
    def require_one_schedule(self) -> "TimerCreate":
        if (self.duration_seconds is None) == (self.due_at is None):
            raise ValueError("provide exactly one of duration_seconds or due_at")
        if self.due_at is not None:
            if self.due_at.tzinfo is None or self.due_at.utcoffset() is None:
                raise ValueError("due_at must include a timezone offset")
            if self.due_at.astimezone(UTC) <= datetime.now(UTC):
                raise ValueError("due_at must be in the future")
        return self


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
    append: bool = False
    animation: str = "pulse"
    stroke_width: float = Field(default=4, ge=1, le=24)
    opacity: float = Field(default=1, ge=0.1, le=1)
    points: list[list[float]] = Field(default_factory=list, max_length=200)
    number: int | None = Field(default=None, ge=1, le=999)


class SignalCreate(BaseModel):
    source: str = Field(min_length=1, max_length=80)
    kind: str = Field(min_length=1, max_length=100)
    severity: SignalSeverity = SignalSeverity.INFO
    title: str = Field(min_length=1, max_length=240)
    summary: str = Field(default="", max_length=4000)
    evidence: dict[str, Any] = Field(default_factory=dict)
    entity_keys: list[str] = Field(default_factory=list, max_length=32)
    dedup_key: str = Field(default="", max_length=300)
    observed_at: datetime = Field(default_factory=utc_now)


class MonitorCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    sources: list[str] = Field(default_factory=list, max_length=16)
    keywords: list[str] = Field(default_factory=list, max_length=32)
    minimum_severity: SignalSeverity = SignalSeverity.MEDIUM
    action: str = Field(default="notify", pattern="^(notify|investigate)$")
    cooldown_seconds: int = Field(default=900, ge=30, le=604800)
    enabled: bool = True


class ProfileEntryUpdate(BaseModel):
    category: str = Field(min_length=1, max_length=40)
    key: str = Field(min_length=1, max_length=120)
    value: str = Field(min_length=1, max_length=4000)
    aliases: list[str] = Field(default_factory=list, max_length=64)
    confirmed: bool = True
    expires_at: datetime | None = None


class GmailConfiguration(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    app_password: str = Field(min_length=8, max_length=200)
    enabled: bool = True
    poll_seconds: int = Field(default=60, ge=30, le=3600)
    initial_sync: str = Field(default="latest", pattern="^(latest|unread)$")


class WhatsAppConfiguration(BaseModel):
    base_url: str = Field(default="http://127.0.0.1:8771", max_length=500)
    token: str = Field(min_length=16, max_length=500)
    enabled: bool = True
    poll_seconds: int = Field(default=3, ge=2, le=300)
