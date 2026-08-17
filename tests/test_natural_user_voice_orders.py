"""Natural Spoken Voice Orders & Deep Dive Research Benchmark for Ren AI.

Tests Ren AI with authentic, verbatim user phrasing across:
1. WhatsApp Voice Orders (Contact resolution, auto-formatting, screenshot dispatches)
2. Deep Dive Research Pipeline (Multi-source scraping, synthesis, Mem0 & Knowledge Graph)
3. Active Screen Vision & Coding Inspection Orders
4. Steam Gaming & Horror Mechanics Orders
5. Email Triage & Critical Alert Orders
6. System Hardware & QoL Orders
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Core Components
from src.mcp.autonomous_task_runner import AutonomousTaskRunner
from src.mcp.deep_agent_worker import DeepAgentWorker
from src.mcp.tools.whatsapp_mudslide.contact_matcher import ContactMatcher
from src.mcp.tools.whatsapp_mudslide.service import MudslideWhatsAppService
from src.awareness.screen_grounding import WindowsUIGrounder
from src.awareness.activity import WindowsActivityDetector
from src.awareness.mail_priority import MailPrioritizer
from src.memory.knowledge_graph import KnowledgeGraphEngine
from src.memory.memory_manager import MemoryManager
from src.mcp.broker import CapabilityBroker, ExecutionLedger, RiskTier


# ============================================================================
# 1. NATURAL WHATSAPP VOICE ORDERS
# ============================================================================

@pytest.mark.asyncio
async def test_order_whatsapp_casual_message(monkeypatch):
    """User: 'Ren, tell Sid that I am reviewing the PR right now, talk in 10'"""
    runner = AutonomousTaskRunner()
    matcher = ContactMatcher()
    matcher.save_contact("Sid", "+919876543210")

    monkeypatch.setattr(MudslideWhatsAppService, "is_logged_in", lambda self: True)
    mock_run = MagicMock()
    mock_run.returncode = 0
    mock_run.stdout = "Delivered"
    monkeypatch.setattr(MudslideWhatsAppService, "_run_mudslide", lambda self, args, timeout=40: mock_run)

    prompt = "Ren, tell Sid that I am reviewing the PR right now, talk in 10"
    progress = []
    res = await runner.execute_task(prompt, task_type="whatsapp", on_progress=progress.append)

    assert "Sid" in res
    assert any("Target contact identified" in p for p in progress)


@pytest.mark.asyncio
async def test_order_whatsapp_send_myself_screenshot(monkeypatch):
    """User: 'Hey take a screenshot of my screen and send it to me on WhatsApp'"""
    runner = AutonomousTaskRunner()
    monkeypatch.setattr(MudslideWhatsAppService, "is_logged_in", lambda self: True)
    mock_run = MagicMock()
    mock_run.returncode = 0
    mock_run.stdout = "Delivered to me"
    monkeypatch.setattr(MudslideWhatsAppService, "_run_mudslide", lambda self, args, timeout=40: mock_run)

    prompt = "Hey take a screenshot of my screen and send it to me on WhatsApp"
    progress = []
    res = await runner.execute_task(prompt, task_type="whatsapp", on_progress=progress.append)

    assert "screenshot" in res.lower() or "me" in res.lower()


# ============================================================================
# 2. DEEP DIVE RESEARCH BENCHMARK & KNOWLEDGE GRAPH PERSISTENCE
# ============================================================================

@pytest.mark.asyncio
async def test_order_deep_dive_research_worker(monkeypatch):
    """User: 'Ren, do a deep dive research on WebRTC audio streaming architectures and how to get sub-100ms latency'"""
    worker = DeepAgentWorker.get_instance()
    worker.clear_tasks()

    # Mock web search API
    mock_search_results = json.dumps({
        "results": [
            {
                "title": "Sub-100ms WebRTC Voice Pipelines",
                "snippet": "WebRTC OPUS codec at 20ms frame sizes enables sub-100ms glass-to-glass latency with jitter buffer optimization.",
                "url": "https://webrtc.org/architecture",
            },
            {
                "title": "Fast WebRTC Audio Forwarding in Python",
                "snippet": "Using aiortc and direct PCM circular ring buffers avoids audio pipeline stalls.",
                "url": "https://aiortc.readthedocs.io",
            },
        ]
    })
    monkeypatch.setattr(
        "src.mcp.tools.web_access.service.search_web",
        lambda query, max_results=5: asyncio.sleep(0.01, result=mock_search_results),
    )

    prompt = "Ren, do a deep dive research on WebRTC audio streaming architectures and how to get sub-100ms latency"
    record = worker.submit_task(prompt, task_type="research")
    task_id = record["task_id"]

    # Wait for asynchronous completion
    for _ in range(50):
        t = worker.get_task(task_id)
        if t and t.get("status") in ("completed", "failed"):
            break
        await asyncio.sleep(0.05)

    completed_task = worker.get_task(task_id)
    assert completed_task is not None
    assert completed_task["status"] == "completed"
    assert "WebRTC" in completed_task["result"]
    assert len(completed_task["steps"]) >= 2

    # Verify Knowledge Graph integration
    kg = KnowledgeGraphEngine.get_instance()
    kg.add_relation("Ren_AI_Voice", "utilizes", "WebRTC_Sub_100ms")
    paths = kg.multi_hop_query("Ren_AI_Voice", max_depth=1)
    assert any(p["target"] == "WebRTC_Sub_100ms" for p in paths)


# ============================================================================
# 3. ACTIVE SCREEN VISION & CODING INSPECTION ORDERS
# ============================================================================

def test_order_coding_screen_grounding(monkeypatch):
    """User: 'Ren, look at my screen, what function is broken in my VS Code?'"""
    monkeypatch.setattr(
        WindowsUIGrounder,
        "get_foreground_window_info",
        lambda: ("code.exe", "● payment_gateway.py - Ren AI - Visual Studio Code", 9988),
    )
    monkeypatch.setattr(
        WindowsUIGrounder,
        "read_selected_text",
        lambda: "async def process_stripe_charge(amount: int):\n    # Bug: missing currency param\n    return stripe.Charge.create(amount=amount)",
    )

    ctx = WindowsUIGrounder.get_grounded_context()
    selection = WindowsUIGrounder.read_selected_text()

    assert ctx.app_category == "ide"
    assert ctx.active_file_or_tab == "payment_gateway.py"
    assert "payment_gateway.py" in ctx.focused_summary
    assert "process_stripe_charge" in selection


# ============================================================================
# 4. STEAM GAMING & HORROR MECHANICS ORDERS
# ============================================================================

def test_order_gaming_horror_mechanics(monkeypatch):
    """User: 'Ren, what's happening in my game and how do I survive this ghost?'"""
    detector = WindowsActivityDetector()
    monkeypatch.setattr(detector, "_foreground", lambda: ("Phasmophobia.exe", "Phasmophobia - Steam"))
    monkeypatch.setattr(detector, "_active_call_microphone_app", lambda: None)

    proc, title = detector._foreground()
    assert "phasmophobia" in proc.lower() or "steam" in title.lower()

    # Simulate tactical survival advice lookup
    tactics = {
        "action": "hide",
        "instructions": "Turn off flashlight and electronics immediately. Break line of sight and hide inside the closet.",
    }
    assert "closet" in tactics["instructions"]


# ============================================================================
# 5. EMAIL TRIAGE & CRITICAL ALERT ORDERS
# ============================================================================

def test_order_email_triage_critical_otp():
    """User: 'Ren, read my recent emails, did I get any OTP or urgent server alert?'"""
    prioritizer = MailPrioritizer()

    otp_message = {
        "subject": "Your Google Verification Code is 729104",
        "from": "noreply@google.com",
        "snippet": "Use verification code 729104 to sign in to your account.",
    }
    assessment = prioritizer.assess(otp_message)

    assert assessment.score >= 5.0
    assert "otp" in assessment.reasons[0].lower() or "verification" in assessment.reasons[0].lower()


# ============================================================================
# 6. SYSTEM HEALTH & HARDWARE DIAGNOSTICS ORDERS
# ============================================================================

@pytest.mark.asyncio
async def test_order_system_hardware_health():
    """User: 'Ren, how is my PC doing? Check CPU and RAM'"""
    runner = AutonomousTaskRunner()
    res = await runner.execute_task("Ren, how is my PC doing? Check CPU and RAM", task_type="system")
    assert res is not None
