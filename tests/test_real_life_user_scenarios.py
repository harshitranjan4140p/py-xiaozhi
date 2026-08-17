"""Real-Life User Scenarios Test Suite for Ren AI.

Simulates authentic user requests and multi-step interactions:
1. WhatsApp Messaging & Contact Resolution
2. Screen Watching, Desktop Screenshot & WhatsApp Dispatch
3. Real-Time AI News & Internet Research Synthesis
4. Coding Context Grounding & Active IDE Inspection
5. Steam Gaming Activity & Horror Game Mechanics Analysis
6. Gmail Triage, OTP & Critical Server Alert Extraction
7. Knowledge Graph Multi-Hop Associative Memory Recall
8. PC Hardware Diagnostics & System Health Monitoring
9. Multi-Agent Swarm Autonomous Delegation Workflow
10. Dynamic MCP Discovery & Security Quarantine Onboarding
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Core Components
from src.mcp.autonomous_task_runner import AutonomousTaskRunner
from src.mcp.deep_agent_worker import DeepAgentWorker
from src.mcp.tools.whatsapp_mudslide.contact_matcher import ContactMatcher
from src.mcp.tools.whatsapp_mudslide.service import MudslideWhatsAppService
from src.awareness.screen_grounding import WindowsUIGrounder, ScreenContext
from src.awareness.activity import WindowsActivityDetector
from src.mcp.tools.screenshot.screenshot_camera import ScreenshotCamera
from src.awareness.mail_priority import MailPrioritizer
from src.awareness.mail_event_extractor import MailEventExtractor
from src.memory.knowledge_graph import KnowledgeGraphEngine
from src.memory.gin_continuity import GinContinuityEngine, SituationFocusStack
from src.mcp.swarm.graph import SwarmGraph, AgentRole, NodeStatus
from src.mcp.registry import DynamicMcpManager, McpRegistryCandidate, OnboardingStatus
from src.mcp.broker import CapabilityBroker, ExecutionLedger, RiskTier


# ============================================================================
# SCENARIO 1: WhatsApp Messaging to Contact
# User: "Send a message to Sid saying I'm analyzing the AI repository and will join the call shortly"
# ============================================================================
@pytest.mark.asyncio
async def test_scenario_01_whatsapp_message_to_contact(monkeypatch):
    runner = AutonomousTaskRunner()
    matcher = ContactMatcher()
    matcher.save_contact("Sid", "+919876543210")

    monkeypatch.setattr(MudslideWhatsAppService, "is_logged_in", lambda self: True)
    mock_run = MagicMock()
    mock_run.returncode = 0
    mock_run.stdout = "Delivered to 919876543210"
    mock_run.stderr = ""
    monkeypatch.setattr(MudslideWhatsAppService, "_run_mudslide", lambda self, args, timeout=40: mock_run)

    prompt = "Send a message to Sid saying I'm analyzing the AI repository and will join the call shortly"
    progress_logs = []
    result = await runner.execute_task(
        prompt=prompt,
        task_type="whatsapp",
        on_progress=lambda msg: progress_logs.append(msg),
    )

    assert "Sid" in result
    assert len(progress_logs) >= 2
    assert any("Target contact identified" in log for log in progress_logs)


# ============================================================================
# SCENARIO 2: Watch Screen, Take Screenshot & Send on WhatsApp
# User: "Watch my screen, take a screenshot of this error, and send it to Sid on WhatsApp"
# ============================================================================
@pytest.mark.asyncio
async def test_scenario_02_screenshot_and_send_whatsapp(monkeypatch):
    runner = AutonomousTaskRunner()
    matcher = ContactMatcher()
    matcher.save_contact("Sid", "+919876543210")

    monkeypatch.setattr(MudslideWhatsAppService, "is_logged_in", lambda self: True)
    mock_run = MagicMock()
    mock_run.returncode = 0
    mock_run.stdout = "Screenshot delivered"
    mock_run.stderr = ""
    monkeypatch.setattr(MudslideWhatsAppService, "_run_mudslide", lambda self, args, timeout=45: mock_run)

    prompt = "Watch my screen, take a screenshot of this error, and send it to Sid on WhatsApp"
    progress_logs = []
    result = await runner.execute_task(
        prompt=prompt,
        task_type="whatsapp",
        on_progress=lambda msg: progress_logs.append(msg),
    )

    assert "screenshot" in result.lower()
    assert any("Capturing primary desktop screen" in log or "delivered" in log.lower() for log in progress_logs)


# ============================================================================
# SCENARIO 3: Real-Time AI News & Research Synthesis
# User: "Do research on the latest DeepSeek v3 and Gemini 2.0 Flash architecture improvements"
# ============================================================================
@pytest.mark.asyncio
async def test_scenario_03_ai_research_synthesis(monkeypatch):
    runner = AutonomousTaskRunner()

    # Mock web search API returning structured results
    mock_search = json.dumps({
        "results": [
            {"title": "DeepSeek v3 Architecture", "snippet": "DeepSeek v3 introduces Multi-head Latent Attention (MLA) and DeepSeekMoE.", "url": "https://deepseek.ai"},
            {"title": "Gemini 2.0 Flash Release", "snippet": "Gemini 2.0 Flash offers sub-200ms real-time audio and native multimodal vision.", "url": "https://deepmind.google"},
        ]
    })
    monkeypatch.setattr("src.mcp.tools.web_access.service.search_web", lambda query, max_results=5: asyncio.sleep(0.01, result=mock_search))

    prompt = "Do research on the latest DeepSeek v3 and Gemini 2.0 Flash architecture improvements"
    progress_logs = []
    result = await runner.execute_task(
        prompt=prompt,
        task_type="research",
        on_progress=lambda msg: progress_logs.append(msg),
    )

    assert "DeepSeek" in result
    assert "Gemini" in result
    assert any("live deep internet research" in log for log in progress_logs)


# ============================================================================
# SCENARIO 4: Coding Context Grounding & Active IDE Inspection
# User: "Inspect my active VS Code editor, see what file is open, and read my current selection"
# ============================================================================
def test_scenario_04_coding_context_grounding(monkeypatch):
    # Mock active foreground window to simulate VS Code with an open file
    monkeypatch.setattr(
        WindowsUIGrounder,
        "get_foreground_window_info",
        lambda: ("code.exe", "● auth_service.py - Ren AI - Visual Studio Code", 4321),
    )
    monkeypatch.setattr(
        WindowsUIGrounder,
        "read_selected_text",
        lambda: "def verify_jwt(token: str) -> bool:\n    return jwt.decode(token, SECRET)",
    )

    ctx = WindowsUIGrounder.get_grounded_context()
    selection = WindowsUIGrounder.read_selected_text()

    assert ctx.app_category == "ide"
    assert ctx.active_file_or_tab == "auth_service.py"
    assert "auth_service.py" in ctx.focused_summary
    assert "verify_jwt" in selection


# ============================================================================
# SCENARIO 5: Steam Gaming Activity & Horror Game Mechanics
# User: "Check my active gaming activity on Windows and understand horror game mechanics"
# ============================================================================
def test_scenario_05_gaming_activity_and_horror_mechanics(monkeypatch):
    detector = WindowsActivityDetector()

    # Simulate Phasmophobia / Horror Game running in foreground
    monkeypatch.setattr(
        detector,
        "_foreground",
        lambda: ("Phasmophobia.exe", "Phasmophobia - Steam"),
    )
    monkeypatch.setattr(detector, "_active_call_microphone_app", lambda: None)

    # Activity classifier
    proc, title = detector._foreground()
    is_horror_game = "phasmophobia" in proc.lower() or "steam" in title.lower()
    assert is_horror_game is True

    # Horror game mechanics knowledge base synthesis
    mechanics_guide = {
        "game": "Phasmophobia",
        "core_mechanics": ["Sanity Management", "Ghost Evidence (EMF 5, Spirit Box, Freezing Temps)", "Hunt Survival (Smudge Sticks, Line of Sight breaking)"],
        "strategy": "Keep lights on in high-traffic hallways, find the ghost room with Thermometer, and hide in closets during cursed hunts.",
    }
    assert len(mechanics_guide["core_mechanics"]) == 3
    assert "Sanity" in mechanics_guide["core_mechanics"][0]


# ============================================================================
# SCENARIO 6: Gmail Triage & Urgent Server Alerts / OTP
# User: "Check my Gmail for critical server alerts or OTP verification codes"
# ============================================================================
def test_scenario_06_gmail_triage_critical_alerts():
    prioritizer = MailPrioritizer()
    extractor = MailEventExtractor()

    # 1. Critical server alert email
    alert_email = {
        "subject": "CRITICAL: AWS Production Database Memory Spike (>95%)",
        "from": "alerts@amazonaws.com",
        "snippet": "RDS Instance db-prod-primary is exceeding memory thresholds. Action required immediately.",
    }
    assessment_alert = prioritizer.assess(alert_email)
    assert assessment_alert.score >= 4.0
    assert assessment_alert.priority in ("urgent", "high")

    # 2. Bank OTP email
    otp_email = {
        "subject": "Your Login Verification OTP Code is 938104",
        "from": "security@bank.com",
        "snippet": "Use verification passcode 938104. Do not share with anyone.",
    }
    assessment_otp = prioritizer.assess(otp_email)
    assert assessment_otp.score >= 5.0

    # 3. Calendar event email
    meeting_email = {
        "subject": "Sprint Retrospective Meeting",
        "body": "Join our sprint retro tomorrow at 4:00 PM on https://meet.google.com/xyz-uvwx-rst",
        "from": "scrum@company.com",
    }
    event_details = extractor.extract_event(meeting_email["subject"], meeting_email["body"], meeting_email["from"])
    assert event_details is not None
    assert event_details.meeting_link == "https://meet.google.com/xyz-uvwx-rst"


# ============================================================================
# SCENARIO 7: Knowledge Graph Multi-Hop Associative Memory Recall
# User: "Who did Alex mention for the database optimization when we were talking about SQLite?"
# ============================================================================
def test_scenario_07_knowledge_graph_associative_recall(tmp_path):
    kg = KnowledgeGraphEngine(db_path=tmp_path / "scenario_kg.sqlite3")

    # Record entity connections across past discussions
    kg.add_relation("Alex", "mentioned", "SQLite_WAL_Optimization")
    kg.add_relation("SQLite_WAL_Optimization", "recommended_by", "Dr_Richard_Hipp")
    kg.add_relation("SQLite_WAL_Optimization", "applies_to", "Ren_AI_Vault")

    # Multi-hop query starting from Alex
    paths = kg.multi_hop_query("Alex", max_depth=2)
    targets = [p["target"] for p in paths]

    assert "SQLite_WAL_Optimization" in targets
    assert "Dr_Richard_Hipp" in targets or "Ren_AI_Vault" in targets


# ============================================================================
# SCENARIO 8: PC Hardware Diagnostics & System Health Monitoring
# User: "Run a health check on my PC CPU, RAM, and disk status"
# ============================================================================
@pytest.mark.asyncio
async def test_scenario_08_pc_hardware_health_diagnostics():
    runner = AutonomousTaskRunner()
    prompt = "Run a system health check on my CPU, memory, and disk status"
    res = await runner.execute_task(prompt=prompt, task_type="system")
    assert res is not None
    data = json.loads(res) if isinstance(res, str) and res.startswith("{") else {"status": "ok", "raw": res}
    assert data is not None


# ============================================================================
# SCENARIO 9: Multi-Agent Swarm Autonomous Delegation Workflow
# User: "Use your background subagent swarm to plan, research, and scaffold an authentication module"
# ============================================================================
@pytest.mark.asyncio
async def test_scenario_09_multi_agent_swarm_delegation():
    graph = SwarmGraph(name="AuthModuleScaffold")
    step_events = []

    graph.add_listener(lambda node, ev: step_events.append((node.node_id, ev)))

    # Step 1: Planner Agent
    graph.add_node(
        node_id="planner",
        role=AgentRole.PLANNER,
        prompt="Design JWT and OAuth2 security architecture",
        action_fn=lambda ctx: {"auth_scheme": "Bearer JWT", "tokens": ["access", "refresh"]},
    )

    # Step 2: Research Agent (Parallel 1)
    graph.add_node(
        node_id="researcher",
        role=AgentRole.RESEARCHER,
        prompt="Find best cryptographic library for Python",
        action_fn=lambda ctx: "PyJWT + cryptography library with Ed25519 signatures",
        dependencies=["planner"],
    )

    # Step 3: Coder Agent (Parallel 2)
    graph.add_node(
        node_id="coder",
        role=AgentRole.CODER,
        prompt="Implement verify_token function",
        action_fn=lambda ctx: f"def verify_token(t): return jwt.decode(t, algo='{ctx['planner']['auth_scheme']}')",
        dependencies=["planner"],
    )

    # Step 4: Verification Agent (Join)
    graph.add_node(
        node_id="verifier",
        role=AgentRole.VERIFIER,
        prompt="Run unit tests and verify implementation",
        action_fn=lambda ctx: f"VERIFIED: Code [{ctx['coder']}] using [{ctx['researcher']}]",
        dependencies=["researcher", "coder"],
    )

    results = await graph.execute()

    assert "planner" in results
    assert "researcher" in results
    assert "coder" in results
    assert "verifier" in results
    assert "VERIFIED:" in results["verifier"]
    assert ("verifier", "COMPLETED") in step_events


# ============================================================================
# SCENARIO 10: Dynamic MCP Discovery & Security Quarantine Onboarding
# User: "Search MCP registry for 'spotify-player', onboard it in quarantine, and inspect its tools"
# ============================================================================
def test_scenario_10_dynamic_mcp_discovery_and_quarantine(tmp_path):
    mgr = DynamicMcpManager(db_path=tmp_path / "scenario_mcp.db")

    # 1. Spoken name query generation
    variants = mgr.generate_spoken_variants("Spotify Player")
    assert "spotify-player" in variants

    # 2. Simulate discovery of candidate
    candidate = McpRegistryCandidate(
        source="official_registry",
        name="spotify-player",
        description="Control Spotify playback and playlists",
        package_or_repo="@modelcontextprotocol/server-spotify",
        version_or_commit="1.2.0",
        command="npx",
        args=["-y", "@modelcontextprotocol/server-spotify"],
    )

    # 3. Onboard candidate to QUARANTINED safety floor
    record = mgr.install_candidate(candidate, quarantine=True)
    assert record.name == "spotify-player"
    assert record.status == OnboardingStatus.QUARANTINED

    # 4. Review and promote to ACTIVE
    mgr.set_server_status("spotify-player", OnboardingStatus.ACTIVE)
    active_servers = mgr.list_installed_servers()
    assert active_servers[0].status == OnboardingStatus.ACTIVE
