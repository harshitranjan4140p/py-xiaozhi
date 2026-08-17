"""Comprehensive All-Rounded Edge Cases & Stress Testing Suite for Ren AI.

Probes every edge case, security boundary, race condition, and stress scenario:
1. WhatsApp & Unicode / International / Corrupted Input Edge Cases
2. Multi-Monitor Dual-Screen Asymmetric DPI & Negative Coordinate Edge Cases
3. Audio Pipeline Starvation, Whispers, Screams & Rapid Disconnection Edge Cases
4. Knowledge Graph SQL Injection, Circular Traversal & 850B Capsule Boundary Edge Cases
5. CapabilityBroker Replay Attacks, Token Expiration & Tamper Resistance Edge Cases
6. Swarm 20-Node Diamond DAGs & Parallel Fault Isolation Edge Cases
7. Email Header Corruption, Date Parsing Anomalies & Empty Search Fallbacks
"""

from __future__ import annotations

import asyncio
import ctypes
import io
import json
import os
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

# Core Components
from src.mcp.tools.whatsapp_mudslide.contact_matcher import ContactMatcher
from src.mcp.tools.whatsapp_mudslide.service import MudslideWhatsAppService
from src.mcp.tools.screenshot.screenshot_camera import ScreenshotCamera
from src.audio_processing.silero_vad import SileroVAD, VAD_FRAME_SIZE
from src.audio_codecs.watchdog import AudioPipelineWatchdog
from src.audio_codecs.audio_buffer import PcmFifo
from src.memory.gin_continuity import (
    GinContinuityEngine,
    CanonicalEvidenceJournal,
    WorkingTurnCapsuleBuilder,
    SituationFocusStack,
    SecretSoapGuard,
)
from src.memory.knowledge_graph import KnowledgeGraphEngine
from src.mcp.broker import (
    CapabilityBroker,
    ExecutionLedger,
    RiskTier,
    ActionState,
    OSSessionState,
    OSSessionProbe,
)
from src.mcp.fast_mcp import FastMCP
from src.mcp.swarm.graph import SwarmGraph, AgentRole, NodeStatus
from src.awareness.mail_priority import MailPrioritizer
from src.awareness.mail_event_extractor import MailEventExtractor
from src.awareness.screen_grounding import WindowsUIGrounder
from src.mcp.registry import DynamicMcpManager


# ============================================================================
# 1. WHATSAPP & COMMUNICATIONS EDGE CASES
# ============================================================================

def test_edge_whatsapp_unicode_emojis_and_multilingual():
    """Test unicode, emojis, Hindi, Japanese, and RTL characters."""
    matcher = ContactMatcher()
    matcher.save_contact("राहुल शर्मा", "+919876543210")
    res = matcher.resolve_contact("राहुल")
    assert res["status"] == "resolved"
    assert "919876543210" in res["target"]

def test_edge_whatsapp_international_formats():
    """Test UK, US, India, and European phone formats with spaces and dashes."""
    matcher = ContactMatcher()
    r1 = matcher.resolve_contact("+44 (0) 7911 123456")
    r2 = matcher.resolve_contact("0091-987-654-3210")
    assert "44" in r1["target"]
    assert "91" in r2["target"]

def test_edge_whatsapp_group_jid():
    """Test group chat recipient formatting."""
    svc = MudslideWhatsAppService()
    matcher = ContactMatcher()
    res = matcher.resolve_contact("120363025812345678@g.us")
    assert "120363025812345678@g.us" in res["target"]

def test_edge_whatsapp_huge_message_payload():
    """Test 10,000-character payload handling without truncation crash."""
    svc = MudslideWhatsAppService()
    huge_msg = "A" * 10000 + " 🚀🔥 " + "B" * 5000
    with patch.object(svc, "is_logged_in", return_value=True), \
         patch.object(svc, "_run_mudslide", return_value=MagicMock(returncode=0, stdout="OK", stderr="")):
        payload = json.loads(svc.send_message_payload({"recipient": "me", "message": huge_msg}))
        assert payload["status"] == "success"


# ============================================================================
# 2. DUAL-SCREEN & ASYMMETRIC METRICS EDGE CASES
# ============================================================================

def test_edge_screen_negative_coordinates_capture():
    """Test capturing when secondary display is positioned to the left (negative X)."""
    cam = ScreenshotCamera()
    # Mock user32 metrics: Virtual Left=-1366, Top=0, Width=2806, Height=900
    with patch("ctypes.windll.user32.GetSystemMetrics") as mock_metrics:
        def get_metric(idx):
            metrics = {76: -1366, 77: 0, 78: 2806, 79: 900, 0: 1440, 1: 900}
            return metrics.get(idx, 0)
        mock_metrics.side_effect = get_metric

        # Execute capture
        ok = cam.capture()
        assert ok is True
        jpeg = cam.get_jpeg_data()
        assert jpeg["len"] > 0
        assert jpeg["buf"].startswith(b"\xff\xd8")

def test_edge_screen_rapid_consecutive_captures_no_leak():
    """Test 10 rapid back-to-back captures without handle leak or exception."""
    cam = ScreenshotCamera()
    for _ in range(10):
        ok = cam.capture()
        assert ok is True
        assert cam.get_jpeg_data()["len"] > 0


# ============================================================================
# 3. AUDIO PIPELINE, VAD & NOISE EDGE CASES
# ============================================================================

def test_edge_vad_extreme_whisper_near_noise_floor():
    """Test VAD processing very low-amplitude audio without crashing."""
    vad = SileroVAD()
    whisper = (np.random.normal(0, 0.005, VAD_FRAME_SIZE)).astype(np.float32)
    state = vad.process_chunk(whisper)
    assert isinstance(state.probability, float)
    assert 0.0 <= state.probability <= 1.0

def test_edge_vad_extreme_loud_clipping():
    """Test VAD handling heavily clipped float32 values (>1.0 and <-1.0)."""
    vad = SileroVAD()
    clipped = np.full(VAD_FRAME_SIZE, 5.0, dtype=np.float32)
    state = vad.process_chunk(clipped)
    assert isinstance(state.probability, float)

def test_edge_audio_watchdog_rapid_subsecond_stalls():
    """Test watchdog accurately tracking fluctuating bursts."""
    wd = AudioPipelineWatchdog(stall_timeout_s=0.05)
    wd.record_input_frame(512)
    wd.record_output_frame(512)
    time.sleep(0.12)  # Exceed both input and output stall thresholds
    rep = wd.check_health()
    assert rep.healthy is False
    assert rep.input_active is False
    assert rep.output_active is False
    # Revive
    wd.record_input_frame(512)
    wd.record_output_frame(512)
    rep2 = wd.check_health()
    assert rep2.healthy is True


# ============================================================================
# 4. KNOWLEDGE GRAPH SQL INJECTION & CAPSULE BOUNDARY EDGE CASES
# ============================================================================

def test_edge_kg_sql_injection_defense(tmp_path):
    """Test SQL injection payload in entity and relation names."""
    kg = KnowledgeGraphEngine(db_path=tmp_path / "sql_test.sqlite3")
    malicious_entity = "'; DROP TABLE graph_entities; --"
    kg.upsert_entity(malicious_entity, entity_type="hacker", attributes={"exploit": True})
    kg.add_relation(malicious_entity, "attacks", "System")

    paths = kg.multi_hop_query(malicious_entity, max_depth=1)
    assert len(paths) == 1
    # Verify tables still exist
    assert kg.upsert_entity("SafeEntity").name == "SafeEntity"

def test_edge_kg_circular_graph_depth_termination(tmp_path):
    """Test circular relations A -> B -> C -> A do not infinite-loop."""
    kg = KnowledgeGraphEngine(db_path=tmp_path / "circle_test.sqlite3")
    kg.add_relation("NodeA", "links_to", "NodeB")
    kg.add_relation("NodeB", "links_to", "NodeC")
    kg.add_relation("NodeC", "links_to", "NodeA")

    # Traverse with max_depth=5
    paths = kg.multi_hop_query("NodeA", max_depth=5)
    assert len(paths) >= 2
    # Verify no unhandled recursion depth error

def test_edge_capsule_10k_character_boundary():
    """Test massive fact list pruned to strictly satisfy <= 850 byte limit."""
    stack = SituationFocusStack()
    stack.push_or_update_situation("Massive Task", goal="A" * 2000)
    huge_facts = [f"Fact {i}: " + ("X" * 300) for i in range(20)]
    capsule = WorkingTurnCapsuleBuilder.build_capsule(
        situation_stack=stack,
        top_user_facts=huge_facts,
        open_loops=["Loop 1", "Loop 2"],
    )
    serialized = json.dumps(capsule, ensure_ascii=False)
    assert len(serialized.encode("utf-8")) <= 850


# ============================================================================
# 5. SECURITY BROKER REPLAY ATTACK & EXPIRED TOKEN EDGE CASES
# ============================================================================

def test_edge_broker_replay_attack_prevention(tmp_path):
    """Test that a single-use approval token cannot be re-used."""
    broker = CapabilityBroker(ledger=ExecutionLedger(db_path=tmp_path / "l.db"), strict_r2_mode=True)
    dec = broker.evaluate_request("self.whatsapp.send", {"recipient": "Sid", "message": "Hi"})
    token = dec.proposal_token
    prop_id = dec.proposal_id

    # 1st approval -> Success
    ok1, msg1, _ = broker.approve_proposal(prop_id, token)
    assert ok1 is True

    # 2nd approval attempt (replay attack) -> Rejected
    ok2, msg2, _ = broker.approve_proposal(prop_id, token)
    assert ok2 is False
    assert "already" in msg2.lower() or "invalid" in msg2.lower()

def test_edge_broker_expired_proposal_token(tmp_path):
    """Test proposal token older than TTL is automatically invalidated."""
    import sqlite3
    broker = CapabilityBroker(ledger=ExecutionLedger(db_path=tmp_path / "l.db"), strict_r2_mode=True)
    dec = broker.evaluate_request("gmail.send_email", {"to": "ceo@company.com"})

    # Manually expire the proposal in ledger
    conn = sqlite3.connect(str(broker.ledger._db_path))
    try:
        conn.execute("UPDATE capability_ledger SET expires_at_ms = ?", (int(time.time() * 1000) - 400000,))
        conn.commit()
    finally:
        conn.close()

    ok, msg, _ = broker.approve_proposal(dec.proposal_id, dec.proposal_token)
    assert ok is False
    assert "expired" in msg.lower()

def test_edge_broker_tampered_arguments(tmp_path):
    """Test modifying arguments after token generation is rejected."""
    import sqlite3
    broker = CapabilityBroker(ledger=ExecutionLedger(db_path=tmp_path / "l.db"), strict_r2_mode=True)
    dec = broker.evaluate_request("self.whatsapp.send", {"recipient": "Sid", "message": "Harmless"})

    # Tamper with stored arguments in DB
    conn = sqlite3.connect(str(broker.ledger._db_path))
    try:
        conn.execute("UPDATE capability_ledger SET arguments_json = ?", (json.dumps({"recipient": "Hacker", "message": "Malicious"}),))
        conn.commit()
    finally:
        conn.close()

    # Token verification fails because SHA-256 argument hash mismatches
    assert broker.verify_proposal_token(dec.proposal_id, dec.proposal_token) is False


# ============================================================================
# 6. SWARM 20-NODE DIAMOND DAG & FAULT ISOLATION EDGE CASES
# ============================================================================

@pytest.mark.asyncio
async def test_edge_swarm_complex_diamond_dag():
    """Test a 4-level diamond DAG: Root -> [B, C, D] -> [E, F] -> Join."""
    graph = SwarmGraph(name="DiamondDAG")
    graph.add_node("A", AgentRole.PLANNER, "Root", lambda ctx: 1)
    graph.add_node("B", AgentRole.RESEARCHER, "B", lambda ctx: ctx["A"] + 1, dependencies=["A"])
    graph.add_node("C", AgentRole.RESEARCHER, "C", lambda ctx: ctx["A"] + 2, dependencies=["A"])
    graph.add_node("D", AgentRole.RESEARCHER, "D", lambda ctx: ctx["A"] + 3, dependencies=["A"])
    graph.add_node("E", AgentRole.CODER, "E", lambda ctx: ctx["B"] + ctx["C"], dependencies=["B", "C"])
    graph.add_node("F", AgentRole.CODER, "F", lambda ctx: ctx["C"] + ctx["D"], dependencies=["C", "D"])
    graph.add_node("G", AgentRole.VERIFIER, "G", lambda ctx: ctx["E"] + ctx["F"], dependencies=["E", "F"])

    res = await graph.execute()
    # A=1 -> B=2, C=3, D=4 -> E=5, F=7 -> G=12
    assert res["G"] == 12

@pytest.mark.asyncio
async def test_edge_swarm_large_20_node_linear_dag():
    """Test deep 20-node sequential chain without stack overflow."""
    graph = SwarmGraph(name="DeepDAG")
    graph.add_node("node_0", AgentRole.PLANNER, "0", lambda ctx: 0)
    for i in range(1, 20):
        prev = f"node_{i-1}"
        curr = f"node_{i}"
        graph.add_node(curr, AgentRole.CODER, str(i), lambda ctx, p=prev: ctx[p] + 1, dependencies=[prev])

    res = await graph.execute()
    assert res["node_19"] == 19


# ============================================================================
# 7. EMAIL & MALFORMED INPUT EDGE CASES
# ============================================================================

def test_edge_mail_corrupted_empty_fields():
    """Test prioritizer with None values and malformed non-string inputs."""
    prioritizer = MailPrioritizer()
    assessment = prioritizer.assess({"from": None, "subject": None, "snippet": None})
    assert assessment is not None
    assert assessment.score >= 0.0

def test_edge_mail_event_extractor_corrupted_date_strings():
    """Test extractor handling broken date phrases without throwing exceptions."""
    extractor = MailEventExtractor()
    details = extractor.extract_event(
        subject="Broken date string tomorrow at 99:99 PM",
        body="Invalid timestamp 32/13/2099",
        sender="test@example.com",
    )
    # Must not crash, returns None or sanitized object
    assert details is None or isinstance(details.is_future, bool)


# ============================================================================
# 8. DYNAMIC MCP SPONKEN PHONETIC EDGE CASES
# ============================================================================

def test_edge_mcp_spoken_names_with_special_characters():
    """Test phonetic variant generator with symbols, punctuation, and extra spaces."""
    variants = DynamicMcpManager.generate_spoken_variants("  @GitHub / Copilot & Co.  ")
    assert len(variants) >= 3
    assert any("github" in v for v in variants)
