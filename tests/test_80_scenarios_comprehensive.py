"""Comprehensive 85-Scenario Test Matrix for Ren AI.

Covers:
1. WhatsApp & Communications (12 Scenarios)
2. Gmail & Awareness (8 Scenarios)
3. Screen Perception & Visual Grounding (10 Scenarios)
4. Audio & Voice Pipeline (10 Scenarios)
5. Memory, Knowledge GraphRAG & Delivery Truth (15 Scenarios)
6. Security, Governance & CapabilityBroker (13 Scenarios)
7. Multi-Agent Swarm & DAG Execution (8 Scenarios)
8. Dynamic MCP Registry & Tools (9 Scenarios)
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

# 1. WhatsApp & Contacts
from src.mcp.tools.whatsapp_mudslide.contact_matcher import ContactMatcher
from src.mcp.tools.whatsapp_mudslide.service import MudslideWhatsAppService
from src.mcp.tools.whatsapp_mudslide.register import register_whatsapp_mudslide_tools

# 2. Gmail
from src.awareness.mail_priority import MailPrioritizer
from src.awareness.mail_event_extractor import MailEventExtractor

# 3. Screen Grounding & Screenshots
from src.awareness.screen_grounding import WindowsUIGrounder, ScreenContext
from src.mcp.tools.screenshot.screenshot_camera import ScreenshotCamera
from src.mcp.tools.capabilities.screen_grounding_tool import screen_get_active_context, screen_read_selection

# 4. Audio & VAD
from src.audio_processing.silero_vad import SileroVAD, VAD_FRAME_SIZE, SAMPLE_RATE
from src.audio_codecs.watchdog import AudioPipelineWatchdog, AudioHealthReport
from src.audio_codecs.audio_buffer import PcmFifo

# 5. Memory, Graph & Delivery Truth
from src.memory.gin_continuity import (
    GinContinuityEngine,
    CanonicalEvidenceJournal,
    WorkingTurnCapsuleBuilder,
    SituationFocusStack,
    SecretSoapGuard,
)
from src.memory.knowledge_graph import KnowledgeGraphEngine
from src.mcp.tools.capabilities.graph_memory_tool import knowledge_graph_query, knowledge_graph_insert

# 6. Security, Broker & Ledger
from src.mcp.broker import (
    CapabilityBroker,
    ExecutionLedger,
    RiskTier,
    ActionState,
    OSSessionState,
    OSSessionProbe,
)
from src.mcp.fast_mcp import FastMCP

# 7. Swarm
from src.mcp.swarm.graph import SwarmGraph, AgentRole, NodeStatus

# 8. Dynamic MCP Registry
from src.mcp.registry import (
    DynamicMcpManager,
    McpRegistryCandidate,
    OnboardingStatus,
)


# ============================================================================
# DOMAIN 1: WHATSAPP & COMMUNICATIONS (Scenarios 1-12)
# ============================================================================

def test_01_contact_matcher_direct_me():
    matcher = ContactMatcher()
    res = matcher.resolve_contact("me")
    assert res["target"] == "me"
    assert res["status"] == "resolved"

def test_02_contact_matcher_phone_digits():
    matcher = ContactMatcher()
    res = matcher.resolve_contact("+919876543210")
    assert "919876543210" in res["target"]

def test_03_contact_matcher_save_and_retrieve():
    matcher = ContactMatcher()
    matcher.save_contact("Alice Smith", "+15551234567")
    res = matcher.resolve_contact("Alice Smith")
    assert res["status"] == "resolved"
    assert "15551234567" in res["target"]

def test_04_contact_matcher_fuzzy_substring():
    matcher = ContactMatcher()
    matcher.save_contact("Bob Developer", "+15559876543")
    res = matcher.resolve_contact("Bob")
    assert res["status"] == "resolved"
    assert "15559876543" in res["target"]

def test_05_contact_matcher_unresolved_fallback_to_me():
    matcher = ContactMatcher()
    res = matcher.resolve_contact("UnknownPersonX")
    assert res["target"] == "me"
    assert "UnknownPersonX" in res["name"]

def test_06_whatsapp_service_logged_in_status():
    svc = MudslideWhatsAppService()
    status = svc.is_logged_in()
    assert isinstance(status, bool)

def test_07_whatsapp_service_get_status_payload():
    svc = MudslideWhatsAppService()
    payload = json.loads(svc.get_status_payload())
    assert "status" in payload
    assert "logged_in" in payload

def test_08_whatsapp_send_missing_params():
    svc = MudslideWhatsAppService()
    res = json.loads(svc.send_message_payload({}))
    assert res["status"] == "error"
    assert "required" in res["message"].lower()

def test_09_whatsapp_send_voice_note_missing_params():
    svc = MudslideWhatsAppService()
    res = json.loads(svc.send_voice_note_payload({}))
    assert res["status"] == "error"

def test_10_whatsapp_send_file_missing_file():
    svc = MudslideWhatsAppService()
    res = json.loads(svc.send_file_payload({"recipient": "me", "file_path": "non_existent.pdf"}))
    assert res["status"] == "error"
    assert "not found" in res["message"].lower()

def test_11_whatsapp_screenshot_payload_generation(monkeypatch):
    svc = MudslideWhatsAppService()
    mock_run = MagicMock()
    mock_run.returncode = 0
    mock_run.stdout = "Delivered"
    mock_run.stderr = ""
    monkeypatch.setattr(svc, "_run_mudslide", lambda args, timeout=45: mock_run)

    res = json.loads(svc.send_screenshot_payload({"recipient": "me", "caption": "Test"}))
    assert res["status"] == "success"
    assert res["recipient"] == "me"

def test_12_whatsapp_mcp_tools_registration():
    tools = []
    register_whatsapp_mudslide_tools(lambda t: tools.append(t))
    tool_names = [t.name for t in tools]
    assert "self.whatsapp.send" in tool_names
    assert "self.whatsapp.send_screenshot" in tool_names
    assert "self.whatsapp.send_voice_note" in tool_names


# ============================================================================
# DOMAIN 2: GMAIL & AWARENESS (Scenarios 13-20)
# ============================================================================

def test_13_mail_prioritizer_urgent_scoring():
    prioritizer = MailPrioritizer()
    assessment = prioritizer.assess({
        "subject": "URGENT: Production Server Down",
        "from": "boss@company.com",
        "snippet": "Please address immediately.",
    })
    assert assessment.score >= 4.0
    assert assessment.priority in ("urgent", "high")

def test_14_mail_prioritizer_newsletter_low_score():
    prioritizer = MailPrioritizer()
    assessment = prioritizer.assess({
        "subject": "Weekly digest: Unsubscribe at bottom",
        "from": "marketing@newsletter.com",
        "snippet": "Here are 10 discounts for you. Click to unsubscribe.",
    })
    assert assessment.score <= 3.0

def test_15_mail_event_extractor_meeting_detection():
    extractor = MailEventExtractor()
    details = extractor.extract_event(
        subject="Design Review Meeting",
        body="Let's meet tomorrow at 3:00 PM on https://meet.google.com/abc-defg-hij",
        sender="lead@company.com",
    )
    assert details is not None
    assert details.meeting_link is not None

def test_16_mail_event_extractor_non_event():
    extractor = MailEventExtractor()
    details = extractor.extract_event(
        subject="Just saying hi",
        body="Hope you have a good weekend.",
        sender="friend@company.com",
    )
    assert details is None

def test_17_mail_prioritizer_empty_inputs():
    prioritizer = MailPrioritizer()
    assessment = prioritizer.assess({})
    assert assessment.score >= 0.0

def test_18_mail_event_extractor_date_parsing():
    extractor = MailEventExtractor()
    details = extractor.extract_event(
        subject="Sync call",
        body="Meeting on August 18 at 3:00 PM",
        sender="manager@company.com",
    )
    assert details is not None

def test_19_mail_prioritizer_security_alert_boost():
    prioritizer = MailPrioritizer()
    assessment = prioritizer.assess({
        "subject": "Security Alert: Unauthorized sign-in attempt",
        "from": "security@bank.com",
        "snippet": "We detected a login from a new device.",
    })
    assert assessment.score >= 5.0

def test_20_mail_prioritizer_otp_high_priority():
    prioritizer = MailPrioritizer()
    assessment = prioritizer.assess({
        "subject": "Your OTP verification code is 482910",
        "from": "auth@bank.com",
        "snippet": "Use code 482910 within 5 minutes.",
    })
    assert assessment.score >= 5.0


# ============================================================================
# DOMAIN 3: SCREEN PERCEPTION & VISUAL GROUNDING (Scenarios 21-30)
# ============================================================================

def test_21_screenshot_camera_initialization():
    cam = ScreenshotCamera()
    assert hasattr(cam, "capture")
    assert hasattr(cam, "analyze")

def test_22_screenshot_camera_capture_execution():
    cam = ScreenshotCamera()
    success = cam.capture()
    assert success is True
    jpeg = cam.get_jpeg_data()
    assert jpeg["len"] > 0
    assert jpeg["buf"].startswith(b"\xff\xd8")  # JPEG magic bytes

def test_23_screenshot_camera_analyze_local_fallback():
    cam = ScreenshotCamera()
    cam.capture()
    res_str = cam.analyze("Inspect screen")
    data = json.loads(res_str)
    assert data["success"] is True
    assert "active_window" in data

def test_24_screen_grounder_foreground_process():
    pname, title, pid = WindowsUIGrounder.get_foreground_window_info()
    assert isinstance(pname, str)
    assert isinstance(title, str)
    assert isinstance(pid, int)

def test_25_screen_grounder_ide_classification():
    with patch.object(WindowsUIGrounder, "get_foreground_window_info", return_value=("code.exe", "● server.py - Ren AI - Visual Studio Code", 101)):
        ctx = WindowsUIGrounder.get_grounded_context()
        assert ctx.app_category == "ide"
        assert ctx.active_file_or_tab == "server.py"

def test_26_screen_grounder_browser_classification():
    with patch.object(WindowsUIGrounder, "get_foreground_window_info", return_value=("chrome.exe", "GitHub PR #42 - Google Chrome", 102)):
        ctx = WindowsUIGrounder.get_grounded_context()
        assert ctx.app_category == "browser"
        assert "GitHub" in ctx.active_file_or_tab

def test_27_screen_grounder_terminal_classification():
    with patch.object(WindowsUIGrounder, "get_foreground_window_info", return_value=("windowsterminal.exe", "PowerShell (d:\\Ren AI)", 103)):
        ctx = WindowsUIGrounder.get_grounded_context()
        assert ctx.app_category == "terminal"

def test_28_screen_read_selection_hook():
    text = WindowsUIGrounder.read_selected_text()
    assert isinstance(text, str)

def test_29_screen_mcp_get_active_context_tool():
    res = json.loads(screen_get_active_context())
    assert "app_name" in res
    assert "focused_summary" in res

def test_30_screen_mcp_read_selection_tool():
    res = json.loads(screen_read_selection())
    assert "selection" in res
    assert "length" in res


# ============================================================================
# DOMAIN 4: AUDIO & VOICE PIPELINE (Scenarios 31-40)
# ============================================================================

def test_31_silero_vad_pure_silence():
    vad = SileroVAD()
    silence = np.zeros(VAD_FRAME_SIZE, dtype=np.float32)
    state = vad.process_chunk(silence)
    assert state.is_speech is False
    assert state.probability < 0.3

def test_32_silero_vad_strong_speech_signal():
    vad = SileroVAD(min_speech_duration_ms=30.0)
    t = np.linspace(0, 0.032, VAD_FRAME_SIZE)
    speech = (0.6 * np.sin(2 * np.pi * 350 * t)).astype(np.float32)
    for _ in range(3):
        state = vad.process_chunk(speech)
    assert state.is_speech is True
    assert state.probability > 0.5

def test_33_silero_vad_speech_start_callback():
    triggered = []
    vad = SileroVAD(
        min_speech_duration_ms=30.0,
        on_speech_start=lambda: triggered.append(True),
    )
    t = np.linspace(0, 0.032, VAD_FRAME_SIZE)
    speech = (0.7 * np.sin(2 * np.pi * 400 * t)).astype(np.float32)
    for _ in range(3):
        vad.process_chunk(speech)
    assert len(triggered) >= 1

def test_34_silero_vad_speech_end_hangover():
    ended = []
    vad = SileroVAD(
        min_speech_duration_ms=30.0,
        min_silence_duration_ms=60.0,
        on_speech_end=lambda: ended.append(True),
    )
    t = np.linspace(0, 0.032, VAD_FRAME_SIZE)
    speech = (0.7 * np.sin(2 * np.pi * 400 * t)).astype(np.float32)
    for _ in range(3):
        vad.process_chunk(speech)

    silence = np.zeros(VAD_FRAME_SIZE, dtype=np.float32)
    for _ in range(6):
        vad.process_chunk(silence)
    assert len(ended) >= 1

def test_35_silero_vad_reset():
    vad = SileroVAD()
    t = np.linspace(0, 0.032, VAD_FRAME_SIZE)
    speech = (0.7 * np.sin(2 * np.pi * 400 * t)).astype(np.float32)
    vad.process_chunk(speech)
    vad.reset()
    assert vad._speech_samples == 0
    assert vad._triggered is False

def test_36_audio_watchdog_frame_recording():
    wd = AudioPipelineWatchdog(stall_timeout_s=1.0)
    wd.record_input_frame(512)
    wd.record_output_frame(512)
    rep = wd.check_health()
    assert rep.healthy is True
    assert rep.consecutive_errors == 0

def test_37_audio_watchdog_consecutive_error_recovery():
    recoveries = []
    wd = AudioPipelineWatchdog(
        max_consecutive_errors=2,
        recovery_hook=lambda: recoveries.append(True),
    )
    wd.record_audio_error("err1")
    assert len(recoveries) == 0
    wd.record_audio_error("err2")
    assert len(recoveries) == 1

def test_38_audio_watchdog_stall_degradation():
    wd = AudioPipelineWatchdog(stall_timeout_s=0.01)
    wd._last_input_ts = time.time() - 0.1
    wd._last_output_ts = time.time() - 0.1
    rep = wd.check_health()
    assert rep.healthy is False
    assert rep.input_active is False

def test_39_pcm_fifo_push_and_pull():
    fifo = PcmFifo(max_samples=1000)
    data = np.ones(200, dtype=np.float32)
    fifo.push(data)
    assert fifo.size == 200
    pulled = fifo.pull(100)
    assert pulled is not None
    assert len(pulled) == 100
    assert np.all(pulled == 1.0)
    assert fifo.size == 100

def test_40_pcm_fifo_overflow_drops_oldest():
    fifo = PcmFifo(max_samples=100)
    fifo.push(np.zeros(80, dtype=np.float32))
    fifo.push(np.ones(50, dtype=np.float32))  # total 130 > 100
    assert fifo.size == 100
    assert fifo.dropped == 30


# ============================================================================
# DOMAIN 5: MEMORY, KNOWLEDGE GRAPH & DELIVERY TRUTH (Scenarios 41-55)
# ============================================================================

def test_41_secret_soap_guard_openai_key():
    raw = "My key is sk-1234567890abcdef1234567890abcdef"
    scrubbed = SecretSoapGuard.cleanse(raw)
    assert "sk-" not in scrubbed or "[REDACTED" in scrubbed

def test_42_secret_soap_guard_bearer_token():
    raw = "Authorization: Bearer my_secret_token_value_here"
    scrubbed = SecretSoapGuard.cleanse(raw)
    assert "Bearer [REDACTED_SECRET]" in scrubbed

def test_43_working_capsule_size_bound():
    stack = SituationFocusStack()
    stack.push_or_update_situation("Revenue Analysis", goal="Analyze Q3 figures")
    capsule = WorkingTurnCapsuleBuilder.build_capsule(
        situation_stack=stack,
        top_user_facts=["User is Harshit", "Project is Ren AI"],
        open_loops=["Audit completion"],
    )
    serialized = json.dumps(capsule)
    assert len(serialized.encode("utf-8")) <= 850

def test_44_delivery_truth_spoken_vs_interrupted(tmp_path):
    journal = CanonicalEvidenceJournal(db_path=tmp_path / "test_gin.db")
    journal.record_turn_start("turn_1", "sess_1", "What is the weather?")
    journal.record_turn_delivery("turn_1", "Full weather text", "Full weather text", was_interrupted=False)
    turns = journal.get_recent_canonical_turns(1)
    assert len(turns) == 1
    assert turns[0]["was_interrupted"] == 0

def test_45_delivery_truth_barge_in_flag(tmp_path):
    journal = CanonicalEvidenceJournal(db_path=tmp_path / "test_gin.db")
    journal.record_turn_start("turn_2", "sess_1", "Tell me a long story")
    journal.record_turn_delivery("turn_2", "Long story...", "Once upon a time", was_interrupted=True)
    turns = journal.get_recent_canonical_turns(1)
    assert turns[0]["was_interrupted"] == 1

def test_46_situation_focus_stack_push_pop():
    stack = SituationFocusStack()
    s1 = stack.push_or_update_situation("Task 1", goal="Draft report")
    assert stack.get_active_situation().title == "Task 1"

def test_47_situation_focus_stack_referents():
    stack = SituationFocusStack()
    stack.push_or_update_situation("Coding", referents={"it": "FastMCP Server"})
    active = stack.get_active_situation()
    assert active.referents["it"] == "FastMCP Server"

def test_48_knowledge_graph_entity_upsert(tmp_path):
    kg = KnowledgeGraphEngine(db_path=tmp_path / "test_kg.sqlite3")
    ent = kg.upsert_entity("Antigravity", entity_type="platform", attributes={"version": "2.0"})
    assert ent.name == "Antigravity"
    assert ent.attributes["version"] == "2.0"

def test_49_knowledge_graph_relation_creation(tmp_path):
    kg = KnowledgeGraphEngine(db_path=tmp_path / "test_kg.sqlite3")
    rel = kg.add_relation("Harshit", "created", "RenAI")
    assert rel.relation_type == "created"
    assert rel.source_id is not None
    assert rel.target_id is not None

def test_50_knowledge_graph_1_hop_query(tmp_path):
    kg = KnowledgeGraphEngine(db_path=tmp_path / "test_kg.sqlite3")
    kg.add_relation("Alice", "recommends", "SQLite")
    paths = kg.multi_hop_query("Alice", max_depth=1)
    assert len(paths) == 1
    assert paths[0]["target"] == "SQLite"

def test_51_knowledge_graph_2_hop_transitive_query(tmp_path):
    kg = KnowledgeGraphEngine(db_path=tmp_path / "test_kg.sqlite3")
    kg.add_relation("Harshit", "uses", "Python")
    kg.add_relation("Python", "has_package", "FastMCP")
    paths = kg.multi_hop_query("Harshit", max_depth=2)
    targets = [p["target"] for p in paths]
    assert "Python" in targets
    assert "FastMCP" in targets

def test_52_knowledge_graph_temporal_episode(tmp_path):
    kg = KnowledgeGraphEngine(db_path=tmp_path / "test_kg.sqlite3")
    ep = kg.record_episode("Security Audit", "Completed R0-R3 CapabilityBroker verification", ["CapabilityBroker", "RenAI"])
    assert ep.topic == "Security Audit"
    timeline = kg.get_timeline(limit=1)
    assert len(timeline) == 1
    assert "Security Audit" in timeline[0]["topic"]

def test_53_knowledge_graph_mcp_query_tool(tmp_path, monkeypatch):
    kg = KnowledgeGraphEngine(db_path=tmp_path / "test_kg.sqlite3")
    kg.add_relation("User", "prefers", "DarkTheme")
    monkeypatch.setattr(KnowledgeGraphEngine, "get_instance", lambda: kg)

    res = json.loads(knowledge_graph_query({"entity": "User", "depth": 1}))
    assert res["total_found"] == 1
    assert res["connections"][0]["target"] == "DarkTheme"

def test_54_knowledge_graph_mcp_insert_tool(tmp_path, monkeypatch):
    kg = KnowledgeGraphEngine(db_path=tmp_path / "test_kg.sqlite3")
    monkeypatch.setattr(KnowledgeGraphEngine, "get_instance", lambda: kg)

    res = json.loads(knowledge_graph_insert({"source": "Project", "relation": "runs_on", "target": "Windows"}))
    assert res["status"] == "success"

def test_55_knowledge_graph_empty_entity_handling(tmp_path):
    kg = KnowledgeGraphEngine(db_path=tmp_path / "test_kg.sqlite3")
    paths = kg.multi_hop_query("NonExistentEntity", max_depth=1)
    assert len(paths) == 0


# ============================================================================
# DOMAIN 6: SECURITY, GOVERNANCE & BROKER (Scenarios 56-68)
# ============================================================================

def test_56_broker_r0_immediate_execution(tmp_path):
    broker = CapabilityBroker(ledger=ExecutionLedger(db_path=tmp_path / "l.db"), strict_r2_mode=True)
    dec = broker.evaluate_request("time.get_current_time", {})
    assert dec.allowed is True
    assert dec.requires_approval is False
    assert dec.risk_tier == RiskTier.R0

def test_57_broker_r1_local_reversible(tmp_path):
    broker = CapabilityBroker(ledger=ExecutionLedger(db_path=tmp_path / "l.db"), strict_r2_mode=True)
    dec = broker.evaluate_request("music.pause", {})
    assert dec.allowed is True
    assert dec.risk_tier == RiskTier.R1

def test_58_broker_r2_strict_approval_required(tmp_path):
    broker = CapabilityBroker(ledger=ExecutionLedger(db_path=tmp_path / "l.db"), strict_r2_mode=True)
    dec = broker.evaluate_request("self.whatsapp.send", {"recipient": "Sid", "message": "Hi"})
    assert dec.allowed is False
    assert dec.requires_approval is True
    assert dec.risk_tier == RiskTier.R2
    assert dec.proposal_id is not None

def test_59_broker_r2_token_verification(tmp_path):
    broker = CapabilityBroker(ledger=ExecutionLedger(db_path=tmp_path / "l.db"), strict_r2_mode=True)
    dec = broker.evaluate_request("self.whatsapp.send", {"recipient": "Sid", "message": "Hi"})
    assert broker.verify_proposal_token(dec.proposal_id, dec.proposal_token) is True
    assert broker.verify_proposal_token(dec.proposal_id, "bad_token") is False

def test_60_broker_r2_proposal_approval(tmp_path):
    broker = CapabilityBroker(ledger=ExecutionLedger(db_path=tmp_path / "l.db"), strict_r2_mode=True)
    dec = broker.evaluate_request("self.whatsapp.send", {"recipient": "Sid", "message": "Hi"})
    ok, msg, rec = broker.approve_proposal(dec.proposal_id, dec.proposal_token)
    assert ok is True
    assert rec.state == ActionState.APPROVED

def test_61_broker_r2_proposal_cancellation(tmp_path):
    broker = CapabilityBroker(ledger=ExecutionLedger(db_path=tmp_path / "l.db"), strict_r2_mode=True)
    dec = broker.evaluate_request("gmail.send_email", {"to": "test@example.com"})
    ok, msg = broker.cancel_proposal(dec.proposal_id, "User declined")
    assert ok is True
    assert broker.ledger.get_action_by_proposal(dec.proposal_id).state == ActionState.CANCELLED

def test_62_broker_r3_destructive_tool_gating(tmp_path):
    broker = CapabilityBroker(ledger=ExecutionLedger(db_path=tmp_path / "l.db"), strict_r2_mode=False)
    dec = broker.evaluate_request("system.delete_all_files", {})
    assert dec.risk_tier == RiskTier.R3
    assert dec.requires_approval is True

def test_63_broker_lock_screen_denies_r1_r2_r3(tmp_path):
    broker = CapabilityBroker(ledger=ExecutionLedger(db_path=tmp_path / "l.db"))
    with patch.object(OSSessionProbe, "get_session_state", return_value=OSSessionState.LOCKED):
        dec_r1 = broker.evaluate_request("music.play", {})
        dec_r2 = broker.evaluate_request("self.whatsapp.send", {"recipient": "me", "message": "hi"})
        assert dec_r1.allowed is False
        assert dec_r2.allowed is False
        assert "os_session_blocked" in dec_r1.reason

def test_64_broker_lock_screen_allows_r0_read_only(tmp_path):
    broker = CapabilityBroker(ledger=ExecutionLedger(db_path=tmp_path / "l.db"))
    with patch.object(OSSessionProbe, "get_session_state", return_value=OSSessionState.LOCKED):
        dec_r0 = broker.evaluate_request("time.get_current_time", {})
        assert dec_r0.allowed is True

def test_65_execution_ledger_persists_action(tmp_path):
    ledger = ExecutionLedger(db_path=tmp_path / "l.db")
    broker = CapabilityBroker(ledger=ledger)
    broker.evaluate_request("test_tool", {"arg": 1})
    actions = ledger.list_pending_approvals()
    assert isinstance(actions, list)

def test_66_broker_argument_hash_determinism():
    h1 = CapabilityBroker.compute_argument_hash("toolA", {"a": 1, "b": 2})
    h2 = CapabilityBroker.compute_argument_hash("toolA", {"b": 2, "a": 1})
    assert h1 == h2

def test_67_broker_read_tools_classified_as_r0(tmp_path):
    broker = CapabilityBroker(ledger=ExecutionLedger(db_path=tmp_path / "l.db"))
    assert broker.get_tool_risk("self.whatsapp.inbox_summary") == RiskTier.R0
    assert broker.get_tool_risk("self.whatsapp.status") == RiskTier.R0
    assert broker.get_tool_risk("take_screenshot") == RiskTier.R0
    assert broker.get_tool_risk("screen.get_active_context") == RiskTier.R0

def test_68_broker_send_tools_classified_as_r2(tmp_path):
    broker = CapabilityBroker(ledger=ExecutionLedger(db_path=tmp_path / "l.db"))
    assert broker.get_tool_risk("self.whatsapp.send") == RiskTier.R2
    assert broker.get_tool_risk("self.whatsapp.send_screenshot") == RiskTier.R2
    assert broker.get_tool_risk("gmail.send_email") == RiskTier.R2


# ============================================================================
# DOMAIN 7: MULTI-AGENT SWARM & DAG EXECUTION (Scenarios 69-76)
# ============================================================================

@pytest.mark.asyncio
async def test_69_swarm_single_node_execution():
    graph = SwarmGraph(name="Single")
    graph.add_node("n1", AgentRole.PLANNER, "Plan", lambda ctx: "Plan Output")
    res = await graph.execute()
    assert res["n1"] == "Plan Output"

@pytest.mark.asyncio
async def test_70_swarm_linear_dependency():
    graph = SwarmGraph(name="Linear")
    graph.add_node("step1", AgentRole.PLANNER, "Step 1", lambda ctx: 10)
    graph.add_node("step2", AgentRole.CODER, "Step 2", lambda ctx: ctx["step1"] * 2, dependencies=["step1"])
    res = await graph.execute()
    assert res["step2"] == 20

@pytest.mark.asyncio
async def test_71_swarm_fan_out_parallel():
    graph = SwarmGraph(name="FanOut")
    graph.add_node("root", AgentRole.PLANNER, "Root", lambda ctx: "Base")
    graph.add_node("branch_a", AgentRole.RESEARCHER, "A", lambda ctx: f"{ctx['root']}_A", dependencies=["root"])
    graph.add_node("branch_b", AgentRole.RESEARCHER, "B", lambda ctx: f"{ctx['root']}_B", dependencies=["root"])
    res = await graph.execute()
    assert res["branch_a"] == "Base_A"
    assert res["branch_b"] == "Base_B"

@pytest.mark.asyncio
async def test_72_swarm_fan_in_join():
    graph = SwarmGraph(name="FanIn")
    graph.add_node("worker1", AgentRole.CODER, "W1", lambda ctx: 5)
    graph.add_node("worker2", AgentRole.CODER, "W2", lambda ctx: 15)
    graph.add_node("join", AgentRole.VERIFIER, "Join", lambda ctx: ctx["worker1"] + ctx["worker2"], dependencies=["worker1", "worker2"])
    res = await graph.execute()
    assert res["join"] == 20

def test_73_swarm_cycle_rejection():
    graph = SwarmGraph(name="Cycle")
    graph.add_node("A", AgentRole.PLANNER, "A", lambda ctx: 1, dependencies=["B"])
    graph.add_node("B", AgentRole.CODER, "B", lambda ctx: 2, dependencies=["A"])
    with pytest.raises(ValueError, match="cycle"):
        asyncio.run(graph.execute())

@pytest.mark.asyncio
async def test_74_swarm_async_coroutine_node():
    graph = SwarmGraph(name="AsyncNode")
    async def async_action(ctx):
        await asyncio.sleep(0.01)
        return "AsyncDone"
    graph.add_node("async_step", AgentRole.RESEARCHER, "Async", async_action)
    res = await graph.execute()
    assert res["async_step"] == "AsyncDone"

@pytest.mark.asyncio
async def test_75_swarm_listener_broadcasting():
    graph = SwarmGraph(name="Listeners")
    events = []
    graph.add_listener(lambda node, ev: events.append((node.node_id, ev)))
    graph.add_node("step", AgentRole.PLANNER, "Step", lambda ctx: "OK")
    await graph.execute()
    assert ("step", "STARTED") in events
    assert ("step", "COMPLETED") in events

@pytest.mark.asyncio
async def test_76_swarm_error_propagation():
    graph = SwarmGraph(name="Error")
    def bad_fn(ctx):
        raise RuntimeError("Swarm worker crashed")
    graph.add_node("fail_node", AgentRole.CODER, "Fail", bad_fn)
    with pytest.raises(RuntimeError, match="Swarm worker crashed"):
        await graph.execute()


# ============================================================================
# DOMAIN 8: DYNAMIC MCP REGISTRY & TOOLS (Scenarios 77-85)
# ============================================================================

def test_77_spoken_variants_hyphenated():
    vars = DynamicMcpManager.generate_spoken_variants("Spotify Player")
    assert "spotify-player" in vars

def test_78_spoken_variants_joined():
    vars = DynamicMcpManager.generate_spoken_variants("Chess With Claw")
    assert "chesswithclaw" in vars

def test_79_spoken_variants_underscore():
    vars = DynamicMcpManager.generate_spoken_variants("Google Drive MCP")
    assert "google_drive_mcp" in vars

def test_80_mcp_candidate_quarantine_default(tmp_path):
    mgr = DynamicMcpManager(db_path=tmp_path / "reg.db")
    cand = McpRegistryCandidate(
        source="official_registry",
        name="weather-server",
        description="Get weather",
        package_or_repo="@mcp/weather",
        version_or_commit="1.0.0",
        command="npx",
        args=["-y", "@mcp/weather"],
    )
    rec = mgr.install_candidate(cand, quarantine=True)
    assert rec.status == OnboardingStatus.QUARANTINED

def test_81_mcp_candidate_promote_to_active(tmp_path):
    mgr = DynamicMcpManager(db_path=tmp_path / "reg.db")
    cand = McpRegistryCandidate(
        source="official_registry",
        name="calc-server",
        description="Calculator",
        package_or_repo="@mcp/calc",
        version_or_commit="1.0.0",
        command="npx",
        args=["-y", "@mcp/calc"],
    )
    mgr.install_candidate(cand)
    ok = mgr.set_server_status("calc-server", OnboardingStatus.ACTIVE)
    assert ok is True
    servers = mgr.list_installed_servers()
    assert servers[0].status == OnboardingStatus.ACTIVE

def test_82_mcp_candidate_disable(tmp_path):
    mgr = DynamicMcpManager(db_path=tmp_path / "reg.db")
    cand = McpRegistryCandidate(
        source="official_registry",
        name="git-mcp",
        description="Git tools",
        package_or_repo="@mcp/git",
        version_or_commit="1.0.0",
        command="npx",
        args=["-y", "@mcp/git"],
    )
    mgr.install_candidate(cand)
    mgr.set_server_status("git-mcp", OnboardingStatus.DISABLED)
    servers = mgr.list_installed_servers()
    assert servers[0].status == OnboardingStatus.DISABLED

def test_83_fast_mcp_tools_list():
    fast_mcp = FastMCP("TestServer", "1.0.0")
    @fast_mcp.tool(name="ping")
    def ping() -> str:
        return "pong"
    assert "ping" in fast_mcp.tools

@pytest.mark.asyncio
async def test_84_fast_mcp_json_rpc_call():
    fast_mcp = FastMCP("TestServer", "1.0.0")
    @fast_mcp.tool(name="add_nums", risk_tier="R0")
    def add_nums(x: int, y: int) -> int:
        return x + y

    replies = []
    await fast_mcp.handle_message(
        json.dumps({
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {"name": "add_nums", "arguments": {"x": 7, "y": 8}},
        }),
        send_callback=lambda msg: replies.append(json.loads(msg)),
    )
    assert len(replies) == 1
    assert replies[0]["result"] == 15

@pytest.mark.asyncio
async def test_85_fast_mcp_unknown_tool_error_handling():
    fast_mcp = FastMCP("TestServer", "1.0.0")
    replies = []
    await fast_mcp.handle_message(
        json.dumps({
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {"name": "non_existent_tool", "arguments": {}},
        }),
        send_callback=lambda msg: replies.append(json.loads(msg)),
    )
    assert len(replies) == 1
    assert "error" in replies[0]
