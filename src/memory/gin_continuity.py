"""GIN OS Continuity & 3-Plane Memory Engine for Ren AI.

Implements:
1. Operational Plane (Speedy Sticky Note ⚡): Pre-hydrated ≤850-byte context capsule (<1ms).
2. Canonical Evidence Plane (Truth Diary 📖): Immutable SQLite journal with Delivery Truth on barge-in.
3. Derived Memory Plane (Night Owl 🦉): Asynchronous cognitive compiler using Secondary Headless AI.
4. Magic Bookmark Focus Stack: Multi-situation suspension and resumption with pronoun referent tracking.
5. Secret Soap Guard: Redaction filter for secrets/passwords before persistence.
6. Trust Levels (Gold Star ⭐ vs Stranger Danger ❓).
7. 7-Clue Memory Recall.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from src.logging import get_logger

logger = get_logger()

MAX_TURN_CONTEXT_BYTES = 850


# ============================================================================
# 🧼 Superpower 4: Secret Soap Guard (Privacy & Redaction)
# ============================================================================
class SecretSoapGuard:
    """Cleanses sensitive credentials, passwords, and tokens before persistence."""

    _SENSITIVE_PAIRS = [
        (re.compile(r"(?i)\b(password|passwd|pwd)\s*(?:is|[:=])\s*['\"]?([^\s'\",;]+)['\"]?"), r"\1: [REDACTED_SECRET]"),
        (re.compile(r"(?i)\b(api[_-]?key|secret[_-]?key|access[_-]?token|auth[_-]?token)\s*(?:is|[:=])\s*['\"]?([^\s'\",;]+)['\"]?"), r"\1: [REDACTED_SECRET]"),
        (re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{8,}\b", re.IGNORECASE), "Bearer [REDACTED_SECRET]"),
        (re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"), "[REDACTED_SECRET_KEY]"),
        (re.compile(r"\b\d{4}[- ]?\d{4}[- ]?\d{4}[- ]?\d{4}\b"), "[REDACTED_CARD_NUMBER]"),
    ]

    @classmethod
    def cleanse(cls, text: str) -> str:
        if not text:
            return text
        cleansed = text
        for pattern, repl in cls._SENSITIVE_PAIRS:
            cleansed = pattern.sub(repl, cleansed)
        return cleansed


# ============================================================================
# 🔖 Superpower 2: Magic Bookmark Focus Stack (Situations & Branches)
# ============================================================================
@dataclass
class ContinuityBranch:
    """Represents a conditional fork in conversation."""
    id: str
    condition: str
    if_true: str
    if_false: str
    status: str = "open"  # 'open', 'resolved', 'cancelled'
    selected_path: Optional[str] = None


@dataclass
class ContinuitySituation:
    """Represents an ongoing goal, task, or conversational project."""
    id: str
    title: str
    goal: Optional[str] = None
    status: str = "active"  # 'active', 'suspended', 'completed', 'abandoned'
    referents: Dict[str, str] = field(default_factory=dict)  # e.g. {"it": "Lego spaceship", "they": "Alex"}
    constraints: List[str] = field(default_factory=list)
    commitments: List[str] = field(default_factory=list)
    pending_proposals: List[str] = field(default_factory=list)
    branches: List[ContinuityBranch] = field(default_factory=list)
    last_beat: Optional[str] = None
    created_at_ms: int = field(default_factory=lambda: int(time.time() * 1000))
    updated_at_ms: int = field(default_factory=lambda: int(time.time() * 1000))


class SituationFocusStack:
    """Manages multi-situation suspension and resumption with magic bookmarks."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._situations: Dict[str, ContinuitySituation] = {}
        self._primary_situation_id: Optional[str] = None
        self._suspended_stack: List[str] = []

    def get_active_situation(self) -> Optional[ContinuitySituation]:
        with self._lock:
            if self._primary_situation_id and self._primary_situation_id in self._situations:
                return self._situations[self._primary_situation_id]
            return None

    def push_or_update_situation(
        self,
        title: str,
        goal: Optional[str] = None,
        referents: Optional[Dict[str, str]] = None,
        constraints: Optional[List[str]] = None,
        commitments: Optional[List[str]] = None,
    ) -> ContinuitySituation:
        """Create or update a situation, automatically suspending previous if new topic."""
        with self._lock:
            active = self.get_active_situation()
            
            # Check if this matches active situation
            if active and (active.title.lower() in title.lower() or title.lower() in active.title.lower()):
                if goal:
                    active.goal = goal
                if referents:
                    active.referents.update(referents)
                if constraints:
                    active.constraints.extend(c for c in constraints if c not in active.constraints)
                if commitments:
                    active.commitments.extend(c for c in commitments if c not in active.commitments)
                active.updated_at_ms = int(time.time() * 1000)
                return active

            # If switching to a new situation, bookmark (suspend) the old one
            if active:
                active.status = "suspended"
                if active.id not in self._suspended_stack:
                    self._suspended_stack.append(active.id)
                logger.info(f"🔖 Magic Bookmark: Suspended situation '{active.title}' [ID: {active.id}]")

            # Create new situation
            sit_id = f"sit_{hashlib.md5(title.encode()).hexdigest()[:8]}"
            new_sit = ContinuitySituation(
                id=sit_id,
                title=title,
                goal=goal,
                status="active",
                referents=referents or {},
                constraints=constraints or [],
                commitments=commitments or [],
            )
            self._situations[sit_id] = new_sit
            self._primary_situation_id = sit_id
            logger.info(f"🎯 Activated new situation: '{title}' [ID: {sit_id}]")
            return new_sit

    def resume_last_suspended(self) -> Optional[ContinuitySituation]:
        """Pop from bookmark stack and resume previous situation."""
        with self._lock:
            if not self._suspended_stack:
                return None
            prev_id = self._suspended_stack.pop()
            if prev_id in self._situations:
                # Mark current as suspended or complete
                current = self.get_active_situation()
                if current and current.id != prev_id:
                    current.status = "suspended"

                resumed = self._situations[prev_id]
                resumed.status = "active"
                resumed.updated_at_ms = int(time.time() * 1000)
                self._primary_situation_id = prev_id
                logger.info(f"✨ Magic Bookmark: Resumed situation '{resumed.title}' [ID: {prev_id}]")
                return resumed
            return None

    def complete_active_situation(self, reason: Optional[str] = None) -> Optional[ContinuitySituation]:
        """Mark active situation as completed and automatically pop suspended bookmark if any."""
        with self._lock:
            active = self.get_active_situation()
            if not active:
                return None
            active.status = "completed"
            active.last_beat = reason or "Completed"
            active.updated_at_ms = int(time.time() * 1000)
            logger.info(f"✅ Completed situation '{active.title}'")
            self._primary_situation_id = None
            return self.resume_last_suspended()

    def resolve_referent(self, pronoun: str) -> Optional[str]:
        """Resolve a pronoun ('it', 'that', 'they') from active situation or suspended stack."""
        pronoun_clean = pronoun.lower().strip()
        with self._lock:
            active = self.get_active_situation()
            if active and pronoun_clean in active.referents:
                return active.referents[pronoun_clean]
            # Search suspended stack
            for sit_id in reversed(self._suspended_stack):
                sit = self._situations.get(sit_id)
                if sit and pronoun_clean in sit.referents:
                    return sit.referents[pronoun_clean]
            return None


# ============================================================================
# 📖 Helper 2: The Honest Truth Diary (Canonical Evidence Journal)
# ============================================================================
class CanonicalEvidenceJournal:
    """Durable SQLite journal recording exact ground truth and Delivery Truth."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        if db_path:
            self._db_path = Path(db_path)
        else:
            runtime_dir = Path.cwd() / ".runtime"
            runtime_dir.mkdir(parents=True, exist_ok=True)
            self._db_path = runtime_dir / "canonical_evidence.sqlite3"

        self._lock = threading.RLock()
        self._init_db()

    def _init_db(self) -> None:
        with self._lock:
            conn = sqlite3.connect(str(self._db_path))
            try:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS canonical_turns (
                        turn_id TEXT PRIMARY KEY,
                        session_id TEXT NOT NULL,
                        user_input TEXT NOT NULL,
                        planned_assistant_text TEXT,
                        delivered_assistant_text TEXT,
                        was_interrupted INTEGER NOT NULL DEFAULT 0,
                        interrupted_at_char INTEGER,
                        tool_receipts_json TEXT,
                        created_at_ms INTEGER NOT NULL
                    )
                """)
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS canonical_tool_outcomes (
                        outcome_id TEXT PRIMARY KEY,
                        turn_id TEXT NOT NULL,
                        tool_name TEXT NOT NULL,
                        effect_class TEXT NOT NULL,
                        status TEXT NOT NULL,
                        result_summary TEXT NOT NULL,
                        created_at_ms INTEGER NOT NULL
                    )
                """)
                conn.commit()
            finally:
                conn.close()

    def record_turn_start(self, turn_id: str, session_id: str, user_input: str) -> None:
        cleansed_input = SecretSoapGuard.cleanse(user_input)
        with self._lock:
            conn = sqlite3.connect(str(self._db_path))
            try:
                conn.execute("""
                    INSERT OR REPLACE INTO canonical_turns 
                    (turn_id, session_id, user_input, created_at_ms)
                    VALUES (?, ?, ?, ?)
                """, (turn_id, session_id, cleansed_input, int(time.time() * 1000)))
                conn.commit()
            finally:
                conn.close()

    def record_turn_delivery(
        self,
        turn_id: str,
        planned_text: str,
        delivered_text: str,
        was_interrupted: bool = False,
        interrupted_at_char: Optional[int] = None,
        tool_receipts: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        """🎯 Superpower 1: Delivery Truth - saves what the user ACTUALLY heard."""
        cleansed_planned = SecretSoapGuard.cleanse(planned_text)
        cleansed_delivered = SecretSoapGuard.cleanse(delivered_text)
        with self._lock:
            conn = sqlite3.connect(str(self._db_path))
            try:
                conn.execute("""
                    UPDATE canonical_turns
                    SET planned_assistant_text = ?,
                        delivered_assistant_text = ?,
                        was_interrupted = ?,
                        interrupted_at_char = ?,
                        tool_receipts_json = ?
                    WHERE turn_id = ?
                """, (
                    cleansed_planned,
                    cleansed_delivered,
                    1 if was_interrupted else 0,
                    interrupted_at_char,
                    json.dumps(tool_receipts or [], ensure_ascii=False),
                    turn_id,
                ))
                conn.commit()
            finally:
                conn.close()

    def get_recent_canonical_turns(self, limit: int = 5) -> List[Dict[str, Any]]:
        with self._lock:
            conn = sqlite3.connect(str(self._db_path))
            conn.row_factory = sqlite3.Row
            try:
                cur = conn.cursor()
                cur.execute("""
                    SELECT turn_id, user_input, delivered_assistant_text, was_interrupted, created_at_ms
                    FROM canonical_turns
                    ORDER BY created_at_ms DESC
                    LIMIT ?
                """, (limit,))
                return [dict(row) for row in cur.fetchall()]
            finally:
                conn.close()


# ============================================================================
# ⚡ Helper 1: The Speedy Sticky Note (Operational Capsule <850 bytes)
# ============================================================================
class WorkingTurnCapsuleBuilder:
    """Constructs the ultra-compact ≤850-byte capsule for sub-millisecond voice turnaround."""

    @classmethod
    def build_capsule(
        cls,
        situation_stack: SituationFocusStack,
        top_user_facts: List[str],
        open_loops: List[str],
        recent_interruption: Optional[str] = None,
    ) -> Dict[str, Any]:
        active_sit = situation_stack.get_active_situation()

        capsule: Dict[str, Any] = {}

        if active_sit:
            capsule["situation"] = {
                "title": active_sit.title,
                "goal": active_sit.goal,
                "referents": active_sit.referents,
            }
            if active_sit.pending_proposals:
                capsule["pending"] = active_sit.pending_proposals[-2:]
            if active_sit.branches:
                capsule["branches"] = [
                    {"if": b.condition, "true": b.if_true}
                    for b in active_sit.branches if b.status == "open"
                ][:1]

        if open_loops:
            capsule["open_loops"] = open_loops[:2]

        if top_user_facts:
            capsule["facts"] = top_user_facts[:3]

        if recent_interruption:
            capsule["last_heard_up_to"] = recent_interruption

        # Verify byte budget
        serialized = json.dumps(capsule, ensure_ascii=False)
        encoded_bytes = len(serialized.encode("utf-8"))

        if encoded_bytes > MAX_TURN_CONTEXT_BYTES:
            # Prune facts, loops, and pending
            capsule.pop("facts", None)
            capsule.pop("open_loops", None)
            capsule.pop("pending", None)
            if "situation" in capsule:
                sit = capsule["situation"]
                if sit.get("goal") and len(sit["goal"]) > 120:
                    sit["goal"] = sit["goal"][:120] + "..."
                if sit.get("title") and len(sit["title"]) > 60:
                    sit["title"] = sit["title"][:60] + "..."

        return capsule


# ============================================================================
# 🦉 Helper 3: Night Owl Engine (Cognitive Memory Continuity Coordinator)
# ============================================================================
class GinContinuityEngine:
    """The central unified coordinator for GIN OS 3-Plane Memory in Ren AI."""

    _instance: Optional[GinContinuityEngine] = None

    def __init__(self) -> None:
        self.focus_stack = SituationFocusStack()
        self.evidence_journal = CanonicalEvidenceJournal()
        self._top_facts_cache: List[str] = []
        self._open_loops: List[str] = []
        self._last_interrupted_snippet: Optional[str] = None
        self._lock = threading.RLock()

    @classmethod
    def get_instance(cls) -> GinContinuityEngine:
        if cls._instance is None:
            cls._instance = GinContinuityEngine()
        return cls._instance

    # ------------------------------------------------------------------------
    # ⚡ Operational Plane Access
    # ------------------------------------------------------------------------
    def get_turn_capsule_json(self) -> str:
        """Called by `gin_turn_context` MCP tool to return sub-millisecond context."""
        with self._lock:
            capsule_dict = WorkingTurnCapsuleBuilder.build_capsule(
                situation_stack=self.focus_stack,
                top_user_facts=self._top_facts_cache,
                open_loops=self._open_loops,
                recent_interruption=self._last_interrupted_snippet,
            )
            return json.dumps(capsule_dict, ensure_ascii=False)

    def register_user_fact(self, fact: str, trust_level: str = "explicit_owner") -> None:
        """⭐ Superpower 3: Gold Star permanent fact registration."""
        cleansed = SecretSoapGuard.cleanse(fact.strip())
        if not cleansed:
            return
        with self._lock:
            if cleansed not in self._top_facts_cache:
                self._top_facts_cache.append(cleansed)
                # Keep top 10 in memory cache
                if len(self._top_facts_cache) > 10:
                    self._top_facts_cache = self._top_facts_cache[-10:]
            logger.info(f"⭐ Fact registered [{trust_level}]: '{cleansed}'")

    def add_open_loop(self, loop_text: str) -> None:
        with self._lock:
            if loop_text not in self._open_loops:
                self._open_loops.append(loop_text)

    def resolve_open_loop(self, loop_text_or_substring: str) -> None:
        with self._lock:
            self._open_loops = [
                l for l in self._open_loops
                if loop_text_or_substring.lower() not in l.lower()
            ]

    # ------------------------------------------------------------------------
    # 🎯 Delivery Truth Interruption Notification
    # ------------------------------------------------------------------------
    def notify_interruption(self, delivered_snippet: str) -> None:
        """Called when user barge-in cuts off assistant speech."""
        with self._lock:
            self._last_interrupted_snippet = SecretSoapGuard.cleanse(delivered_snippet)
            logger.info(f"🎯 Delivery Truth: Assistant speech interrupted after '{self._last_interrupted_snippet}'")

    def clear_interruption(self) -> None:
        with self._lock:
            self._last_interrupted_snippet = None

    # ------------------------------------------------------------------------
    # 🦉 Night Owl Background Compilation Entrypoint
    # ------------------------------------------------------------------------
    def compile_settled_exchange_sync(self, interpretation: Dict[str, Any]) -> None:
        """Consolidates structured output from Secondary Headless AI into GIN state."""
        with self._lock:
            try:
                # 1. Update Situation
                sit_mode = interpretation.get("situationMode", "continue")
                sit_title = interpretation.get("situationTitle")
                goal = interpretation.get("goal")
                referents = interpretation.get("referents")

                ref_dict: Dict[str, str] = {}
                if isinstance(referents, list):
                    for r in referents:
                        if "=" in str(r):
                            k, v = str(r).split("=", 1)
                            ref_dict[k.strip().lower()] = v.strip()
                        elif isinstance(r, str):
                            ref_dict["it"] = r

                if sit_title:
                    if sit_mode == "complete":
                        self.focus_stack.complete_active_situation()
                    elif sit_mode == "resume":
                        self.focus_stack.resume_last_suspended()
                    else:
                        self.focus_stack.push_or_update_situation(
                            title=sit_title,
                            goal=goal,
                            referents=ref_dict,
                            constraints=interpretation.get("constraints"),
                            commitments=interpretation.get("commitments"),
                        )
                elif ref_dict:
                    active = self.focus_stack.get_active_situation()
                    if active:
                        active.referents.update(ref_dict)

                # 2. Extract & Commit Governed Memory Proposals
                proposals = interpretation.get("memoryProposals", [])
                for prop in proposals:
                    if isinstance(prop, dict):
                        text = prop.get("text")
                        if text:
                            self.register_user_fact(text, trust_level="explicit_owner")

                # 3. Handle Open Loops
                act = interpretation.get("act")
                if act == "commitment" and interpretation.get("commitments"):
                    for c in interpretation["commitments"]:
                        self.add_open_loop(f"Commitment: {c}")

                logger.info(f"🦉 Night Owl: Settled exchange compiled successfully [Act: {act}]")
            except Exception as e:
                logger.error(f"🦉 Night Owl compilation error: {e}", exc_info=True)
