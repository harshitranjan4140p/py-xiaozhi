"""Tests for 3-Plane Memory Engine, Delivery Truth, and Capsule Hydration."""

import json
import pytest
from pathlib import Path
import tempfile
import time

from src.memory.gin_continuity import (
    SecretSoapGuard,
    SituationFocusStack,
    WorkingTurnCapsuleBuilder,
    CanonicalEvidenceJournal,
    GinContinuityEngine,
    MAX_TURN_CONTEXT_BYTES,
)
from src.mcp.tools.capabilities.gin_tools import gin_turn_context, gin_orchestrate


def test_secret_soap_guard():
    raw = "My password is supersecret123 and my api_key: sk-123456789012345678901234"
    cleansed = SecretSoapGuard.cleanse(raw)
    assert "supersecret123" not in cleansed
    assert "[REDACTED_SECRET]" in cleansed or "[REDACTED_SECRET_KEY]" in cleansed


def test_situation_focus_stack_and_magic_bookmarks():
    stack = SituationFocusStack()
    
    # 1. Start situation A
    sit_a = stack.push_or_update_situation(
        title="Lego Starship Build",
        goal="Assemble the main fuselage",
        referents={"it": "Millennium Falcon model", "they": "Alex and Jamie"},
        constraints=["Keep parts organized in tray"],
    )
    assert sit_a.status == "active"
    assert stack.get_active_situation().title == "Lego Starship Build"
    assert stack.resolve_referent("it") == "Millennium Falcon model"

    # 2. Switch to situation B (auto-suspends A)
    sit_b = stack.push_or_update_situation(
        title="Order Pizza Lunch",
        goal="Order pepperoni and cheese",
        referents={"it": "Pepperoni pizza"},
    )
    assert sit_b.status == "active"
    assert stack.get_active_situation().title == "Order Pizza Lunch"
    assert stack.resolve_referent("it") == "Pepperoni pizza"
    assert len(stack._suspended_stack) == 1

    # 3. Complete situation B (auto-resumes A from bookmark)
    resumed = stack.complete_active_situation(reason="Pizza ordered successfully")
    assert resumed is not None
    assert resumed.title == "Lego Starship Build"
    assert resumed.status == "active"
    assert stack.resolve_referent("it") == "Millennium Falcon model"


def test_canonical_evidence_journal(tmp_path):
    db_path = tmp_path / "canonical_test.db"
    journal = CanonicalEvidenceJournal(db_path=db_path)

    # Record turn start
    turn_id = "turn_123"
    journal.record_turn_start(turn_id, session_id="sess_01", user_input="What's the weather today?")
    
    # Record delivery with barge-in interruption
    journal.record_turn_delivery(
        turn_id=turn_id,
        planned_text="The weather is 22 degrees and sunny with light winds.",
        delivered_text="The weather is 22 degrees and",
        was_interrupted=True,
        interrupted_at_char=29,
        tool_receipts=[{"tool": "weather.get_weather", "status": "ok"}],
    )

    recent = journal.get_recent_canonical_turns(limit=5)
    assert len(recent) == 1
    rec = recent[0]
    assert rec["turn_id"] == "turn_123"
    assert rec["delivered_assistant_text"] == "The weather is 22 degrees and"
    assert rec["was_interrupted"] == 1


def test_working_turn_capsule_size_budget():
    stack = SituationFocusStack()
    stack.push_or_update_situation(
        title="Project Antigravity Migration",
        goal="Migrate all 4 phases into Ren AI codebase",
        referents={"it": "Ren AI 2.0 release"},
    )

    facts = [f"Fact number {i}: User prefers clean Pythonic architecture" for i in range(20)]
    open_loops = ["Complete Phase 2 tests", "Check MCP registry integration"]

    capsule = WorkingTurnCapsuleBuilder.build_capsule(
        situation_stack=stack,
        top_user_facts=facts,
        open_loops=open_loops,
        recent_interruption="Phase 1 is complete and",
    )

    serialized = json.dumps(capsule, ensure_ascii=False)
    encoded_len = len(serialized.encode("utf-8"))
    assert encoded_len <= MAX_TURN_CONTEXT_BYTES
    assert "situation" in capsule
    assert capsule["situation"]["title"] == "Project Antigravity Migration"


def test_night_owl_cognitive_compilation():
    engine = GinContinuityEngine.get_instance()
    
    # Simulate structured output from Secondary AI Reasoner
    interpretation = {
        "situationMode": "start",
        "situationTitle": "Weekend Trip Planning",
        "goal": "Book hotel in Kyoto",
        "referents": ["destination=Kyoto", "hotel=Park Hyatt"],
        "memoryProposals": [{"text": "User loves staying at Park Hyatt hotels"}],
        "act": "commitment",
        "commitments": ["Send hotel confirmation by 6 PM"],
    }

    engine.compile_settled_exchange_sync(interpretation)
    
    active_sit = engine.focus_stack.get_active_situation()
    assert active_sit is not None
    assert active_sit.title == "Weekend Trip Planning"
    assert active_sit.referents.get("hotel") == "Park Hyatt"

    # Verify fact stored
    assert any("Park Hyatt" in f for f in engine._top_facts_cache)

    # Verify gin_turn_context fast recall
    ctx_str = gin_turn_context()
    ctx_data = json.loads(ctx_str)
    assert ctx_data["situation"]["title"] == "Weekend Trip Planning"
