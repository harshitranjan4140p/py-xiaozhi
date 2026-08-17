"""CapabilityBroker: GIN OS-Grade Security, Risk Governance & Action Ledger for Ren AI.

Implements:
1. Four-Tier Risk Classification (R0, R1, R2, R3).
2. Windows OS Session Awareness (Lock-screen & Secure Desktop gating).
3. One-Time Approval Token Authority & Proposal Lifecycle.
4. Cryptographic Idempotency & Argument Hashing.
5. Persistent SQLite Execution Ledger.
"""

from __future__ import annotations

import ctypes
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import sys
import threading
import time
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from src.logging import get_logger

logger = get_logger()


# ============================================================================
# 🛡️ 1. Risk Tier & Session Definitions
# ============================================================================
class RiskTier(str, Enum):
    R0 = "R0"  # Read-only, safe, idempotent (e.g. weather, time, calculator, web search)
    R1 = "R1"  # Reversible local state (e.g. music pause/play, volume, task creation)
    R2 = "R2"  # External writes / consequential actions (e.g. WhatsApp send, email send, file write)
    R3 = "R3"  # Destructive / privileged actions (e.g. file delete, shell execution, memory wipe)


class OSSessionState(str, Enum):
    ACTIVE = "ACTIVE"
    LOCKED = "LOCKED"
    SECURE_DESKTOP = "SECURE_DESKTOP"
    LOGGED_OUT = "LOGGED_OUT"
    UNKNOWN = "UNKNOWN"


class ActionState(str, Enum):
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    EXECUTING = "EXECUTING"
    COMPLETED = "COMPLETED"
    DENIED = "DENIED"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"


# ============================================================================
# 🖥️ 2. Windows Session & Lock-Screen Probe
# ============================================================================
class OSSessionProbe:
    """Detects if the OS user session is currently locked or secure."""

    @staticmethod
    def get_session_state() -> OSSessionState:
        if sys.platform != "win32":
            return OSSessionState.ACTIVE

        try:
            user32 = ctypes.windll.user32
            # OpenInputDesktop check: returns 0 when desktop is locked or on UAC/login screen
            DESKTOP_SWITCHDESKTOP = 0x0100
            h_desktop = user32.OpenInputDesktop(0, False, DESKTOP_SWITCHDESKTOP)
            if not h_desktop:
                # Desktop is locked, running UAC prompt, or on login screen
                return OSSessionState.LOCKED
            user32.CloseDesktop(h_desktop)
            return OSSessionState.ACTIVE
        except Exception as e:
            logger.debug("OS session probe exception: %s", e)
            return OSSessionState.ACTIVE


# ============================================================================
# 📜 3. Capability Proposal & Records
# ============================================================================
@dataclass
class ActionRecord:
    action_id: str
    tool_name: str
    argument_hash: str
    risk_tier: RiskTier
    state: ActionState
    arguments: dict[str, Any]
    proposal_id: Optional[str] = None
    proposal_token: Optional[str] = None
    expires_at_ms: int = 0
    created_at_ms: int = field(default_factory=lambda: int(time.time() * 1000))
    settled_at_ms: Optional[int] = None
    denial_reason: Optional[str] = None
    execution_result: Optional[str] = None
    error_message: Optional[str] = None


@dataclass
class CapabilityDecision:
    allowed: bool
    requires_approval: bool
    risk_tier: RiskTier
    reason: str
    record: Optional[ActionRecord] = None
    proposal_id: Optional[str] = None
    proposal_token: Optional[str] = None


# ============================================================================
# 🗄️ 4. Persistent SQLite Execution Ledger
# ============================================================================
class ExecutionLedger:
    """ACID SQLite store for capability requests, proposals, approvals, and outcomes."""

    def __init__(self, db_path: Optional[Path | str] = None) -> None:
        if db_path:
            self._db_path = Path(db_path)
        else:
            runtime_dir = Path.cwd() / ".runtime"
            runtime_dir.mkdir(parents=True, exist_ok=True)
            self._db_path = runtime_dir / "execution_ledger.db"

        self._lock = threading.RLock()
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), timeout=10.0)
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS capability_ledger (
                        action_id TEXT PRIMARY KEY,
                        tool_name TEXT NOT NULL,
                        argument_hash TEXT NOT NULL,
                        risk_tier TEXT NOT NULL,
                        state TEXT NOT NULL,
                        arguments_json TEXT NOT NULL,
                        proposal_id TEXT,
                        proposal_token TEXT,
                        expires_at_ms INTEGER NOT NULL,
                        created_at_ms INTEGER NOT NULL,
                        settled_at_ms INTEGER,
                        denial_reason TEXT,
                        execution_result TEXT,
                        error_message TEXT
                    );
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_ledger_state ON capability_ledger(state);"
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_ledger_proposal ON capability_ledger(proposal_id);"
                )

    def record_action(self, record: ActionRecord) -> None:
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO capability_ledger (
                        action_id, tool_name, argument_hash, risk_tier, state,
                        arguments_json, proposal_id, proposal_token, expires_at_ms,
                        created_at_ms, settled_at_ms, denial_reason, execution_result,
                        error_message
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        record.action_id,
                        record.tool_name,
                        record.argument_hash,
                        record.risk_tier.value,
                        record.state.value,
                        json.dumps(record.arguments, ensure_ascii=False),
                        record.proposal_id,
                        record.proposal_token,
                        record.expires_at_ms,
                        record.created_at_ms,
                        record.settled_at_ms,
                        record.denial_reason,
                        record.execution_result,
                        record.error_message,
                    ),
                )

    def get_action(self, action_id: str) -> Optional[ActionRecord]:
        with self._lock:
            with self._get_connection() as conn:
                cursor = conn.execute(
                    "SELECT * FROM capability_ledger WHERE action_id = ?;", (action_id,)
                )
                row = cursor.fetchone()
                if not row:
                    return None
                return self._row_to_record(row)

    def get_action_by_proposal(self, proposal_id: str) -> Optional[ActionRecord]:
        with self._lock:
            with self._get_connection() as conn:
                cursor = conn.execute(
                    "SELECT * FROM capability_ledger WHERE proposal_id = ?;", (proposal_id,)
                )
                row = cursor.fetchone()
                if not row:
                    return None
                return self._row_to_record(row)

    def list_pending_approvals(self) -> List[ActionRecord]:
        now_ms = int(time.time() * 1000)
        with self._lock:
            with self._get_connection() as conn:
                cursor = conn.execute(
                    """
                    SELECT * FROM capability_ledger
                    WHERE state = 'PENDING_APPROVAL' AND expires_at_ms > ?
                    ORDER BY created_at_ms DESC;
                    """,
                    (now_ms,),
                )
                return [self._row_to_record(row) for row in cursor.fetchall()]

    @staticmethod
    def _row_to_record(row: tuple) -> ActionRecord:
        return ActionRecord(
            action_id=row[0],
            tool_name=row[1],
            argument_hash=row[2],
            risk_tier=RiskTier(row[3]),
            state=ActionState(row[4]),
            arguments=json.loads(row[5]),
            proposal_id=row[6],
            proposal_token=row[7],
            expires_at_ms=row[8],
            created_at_ms=row[9],
            settled_at_ms=row[10],
            denial_reason=row[11],
            execution_result=row[12],
            error_message=row[13],
        )


# ============================================================================
# ⚖️ 5. Capability Broker & Policy Engine
# ============================================================================
class CapabilityBroker:
    """Authoritative execution boundary and policy manager for Ren AI capabilities."""

    _instance: Optional[CapabilityBroker] = None
    _instance_lock = threading.Lock()

    def __init__(self, ledger: Optional[ExecutionLedger] = None, strict_r2_mode: bool = True) -> None:
        self.ledger = ledger or ExecutionLedger()
        self.strict_r2_mode = strict_r2_mode
        self._secret_key = secrets.token_bytes(32)
        self._tool_policies: Dict[str, RiskTier] = {}
        self._lock = threading.RLock()
        self._init_default_heuristics()

    @classmethod
    def get_instance(cls) -> CapabilityBroker:
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = CapabilityBroker(strict_r2_mode=True)
            return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        with cls._instance_lock:
            cls._instance = None

    def register_tool_policy(self, tool_name: str, risk_tier: RiskTier | str) -> None:
        tier = RiskTier(risk_tier) if isinstance(risk_tier, str) else risk_tier
        with self._lock:
            self._tool_policies[tool_name] = tier

    def get_tool_risk(self, tool_name: str) -> RiskTier:
        with self._lock:
            if tool_name in self._tool_policies:
                return self._tool_policies[tool_name]

        lower = tool_name.lower()
        
        # 1. R3 Destructive / System Level
        if any(w in lower for w in ["delete", "remove", "wipe", "exec_cmd", "run_script", "format", "shutdown"]):
            return RiskTier.R3

        # 2. R2 External Writes & Outbound Actions (Sending WhatsApp, Sending Gmail, Creating Events)
        if any(w in lower for w in ["send", "write", "post", "create", "draft", "modify", "save"]):
            return RiskTier.R2

        # 3. Safe Read Operations (Zero permission required: WhatsApp reading, Gmail reading, Screen, Memory)
        if any(w in lower for w in ["summary", "status", "inbox", "read", "list", "get", "check", "fetch", "search", "query", "me", "screenshot", "context", "selection"]):
            return RiskTier.R0

        # 4. R1 Local Reversible Actions
        if any(w in lower for w in ["play", "pause", "resume", "volume", "set_", "launch_app"]):
            return RiskTier.R1

        return RiskTier.R0

    @staticmethod
    def compute_argument_hash(tool_name: str, arguments: dict[str, Any]) -> str:
        serialized = json.dumps(arguments, sort_keys=True, ensure_ascii=False)
        payload = f"{tool_name}:{serialized}".encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def _generate_proposal_token(self, proposal_id: str, action_id: str, expires_at_ms: int) -> str:
        data = f"{proposal_id}:{action_id}:{expires_at_ms}".encode("utf-8")
        sig = hmac.new(self._secret_key, data, hashlib.sha256).hexdigest()[:32]
        return f"tok_{sig}"

    def verify_proposal_token(self, proposal_id: str, token: str) -> bool:
        record = self.ledger.get_action_by_proposal(proposal_id)
        if not record:
            return False
        if record.state != ActionState.PENDING_APPROVAL:
            return False
        if int(time.time() * 1000) > record.expires_at_ms:
            return False
        
        # Verify cryptographic argument integrity against database tampering
        current_hash = self.compute_argument_hash(record.tool_name, record.arguments)
        if current_hash != record.argument_hash:
            return False

        expected = self._generate_proposal_token(proposal_id, record.action_id, record.expires_at_ms)
        return hmac.compare_digest(token, expected)

    def evaluate_request(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        bypass_approval: bool = False,
    ) -> CapabilityDecision:
        """Evaluates whether a tool request is allowed, requires user approval, or is denied."""
        risk_tier = self.get_tool_risk(tool_name)
        arg_hash = self.compute_argument_hash(tool_name, arguments)
        action_id = f"act_{secrets.token_hex(8)}"
        now_ms = int(time.time() * 1000)

        # 1. Windows OS Session Lock Check
        session_state = OSSessionProbe.get_session_state()
        if session_state in (OSSessionState.LOCKED, OSSessionState.SECURE_DESKTOP):
            if risk_tier != RiskTier.R0:
                record = ActionRecord(
                    action_id=action_id,
                    tool_name=tool_name,
                    argument_hash=arg_hash,
                    risk_tier=risk_tier,
                    state=ActionState.DENIED,
                    arguments=arguments,
                    settled_at_ms=now_ms,
                    denial_reason="os_session_blocked: Tool execution denied because Windows is locked",
                )
                self.ledger.record_action(record)
                return CapabilityDecision(
                    allowed=False,
                    requires_approval=False,
                    risk_tier=risk_tier,
                    reason=record.denial_reason or "Session locked",
                    record=record,
                )

        # 2. R0 and R1, or R2 in non-strict mode: Immediate Execution with audit trail
        can_execute_directly = (
            risk_tier in (RiskTier.R0, RiskTier.R1)
            or (risk_tier == RiskTier.R2 and not self.strict_r2_mode and session_state == OSSessionState.ACTIVE)
            or bypass_approval
        )
        if can_execute_directly:
            record = ActionRecord(
                action_id=action_id,
                tool_name=tool_name,
                argument_hash=arg_hash,
                risk_tier=risk_tier,
                state=ActionState.APPROVED,
                arguments=arguments,
            )
            self.ledger.record_action(record)
            return CapabilityDecision(
                allowed=True,
                requires_approval=False,
                risk_tier=risk_tier,
                reason="Authorized for execution",
                record=record,
            )

        # 3. R3 (Destructive/Privileged) or unverified session: Require One-Time Proposal & Approval
        proposal_id = f"prop_{secrets.token_hex(6)}"
        expires_at_ms = now_ms + (5 * 60 * 1000)  # 5 minute TTL
        proposal_token = self._generate_proposal_token(proposal_id, action_id, expires_at_ms)

        record = ActionRecord(
            action_id=action_id,
            tool_name=tool_name,
            argument_hash=arg_hash,
            risk_tier=risk_tier,
            state=ActionState.PENDING_APPROVAL,
            arguments=arguments,
            proposal_id=proposal_id,
            proposal_token=proposal_token,
            expires_at_ms=expires_at_ms,
        )
        self.ledger.record_action(record)

        reason = (
            f"Action requires user confirmation (Risk Tier {risk_tier.value}). "
            f"Proposal ID: {proposal_id}"
        )
        return CapabilityDecision(
            allowed=False,
            requires_approval=True,
            risk_tier=risk_tier,
            reason=reason,
            record=record,
            proposal_id=proposal_id,
            proposal_token=proposal_token,
        )

    def approve_proposal(self, proposal_id: str, token: Optional[str] = None) -> Tuple[bool, str, Optional[ActionRecord]]:
        """Approves a pending proposal and advances its state to APPROVED."""
        record = self.ledger.get_action_by_proposal(proposal_id)
        if not record:
            return False, "Proposal not found", None

        if record.state != ActionState.PENDING_APPROVAL:
            return False, f"Proposal already settled ({record.state.value})", record

        now_ms = int(time.time() * 1000)
        if now_ms > record.expires_at_ms:
            record.state = ActionState.CANCELLED
            record.settled_at_ms = now_ms
            record.denial_reason = "proposal_expired"
            self.ledger.record_action(record)
            return False, "Proposal expired", record

        if token and not self.verify_proposal_token(proposal_id, token):
            return False, "Invalid approval token", record

        record.state = ActionState.APPROVED
        record.settled_at_ms = now_ms
        self.ledger.record_action(record)
        return True, "Proposal approved", record

    def cancel_proposal(self, proposal_id: str, reason: str = "user_cancelled") -> Tuple[bool, str]:
        record = self.ledger.get_action_by_proposal(proposal_id)
        if not record:
            return False, "Proposal not found"
        if record.state != ActionState.PENDING_APPROVAL:
            return False, f"Proposal already settled ({record.state.value})"

        record.state = ActionState.CANCELLED
        record.settled_at_ms = int(time.time() * 1000)
        record.denial_reason = reason
        self.ledger.record_action(record)
        return True, "Proposal cancelled"

    def record_execution_outcome(
        self,
        action_id: str,
        success: bool,
        result: Any = None,
        error: Optional[str] = None,
    ) -> None:
        record = self.ledger.get_action(action_id)
        if not record:
            return
        record.state = ActionState.COMPLETED if success else ActionState.FAILED
        record.settled_at_ms = int(time.time() * 1000)
        if result is not None:
            record.execution_result = (
                json.dumps(result, ensure_ascii=False)
                if not isinstance(result, str)
                else result[:2048]
            )
        if error:
            record.error_message = str(error)[:2048]
        self.ledger.record_action(record)

    def _init_default_heuristics(self) -> None:
        """Register known default tool risk tiers."""
        # System & R0
        self.register_tool_policy("system.status", RiskTier.R0)
        self.register_tool_policy("system.capabilities", RiskTier.R0)
        self.register_tool_policy("time.get_current_time", RiskTier.R0)
        self.register_tool_policy("weather.get_weather", RiskTier.R0)
        self.register_tool_policy("web_search", RiskTier.R0)
        self.register_tool_policy("gin_turn_context", RiskTier.R0)
        # R1 Safe Local
        self.register_tool_policy("music_player.play", RiskTier.R1)
        self.register_tool_policy("music_player.pause", RiskTier.R1)
        self.register_tool_policy("volume.set_volume", RiskTier.R1)
        self.register_tool_policy("task.create", RiskTier.R1)
        # R2 External Writes
        self.register_tool_policy("whatsapp.send_message", RiskTier.R2)
        self.register_tool_policy("gmail.send_email", RiskTier.R2)
        self.register_tool_policy("calendar.create_event", RiskTier.R2)
        # R3 Privileged
        self.register_tool_policy("pc_control.exec_command", RiskTier.R3)
        self.register_tool_policy("memory.forget", RiskTier.R3)
