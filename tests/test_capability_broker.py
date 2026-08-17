"""Tests for CapabilityBroker, R0-R3 Risk Governance, and Execution Ledger."""

import json
import pytest
from pathlib import Path
import tempfile
import time

from src.mcp.broker import (
    CapabilityBroker,
    ExecutionLedger,
    RiskTier,
    ActionState,
    OSSessionState,
    OSSessionProbe,
    ActionRecord,
)
from src.mcp.fast_mcp import FastMCP


@pytest.fixture
def temp_ledger(tmp_path):
    db_file = tmp_path / "test_ledger.db"
    return ExecutionLedger(db_file)


@pytest.fixture
def broker(temp_ledger):
    return CapabilityBroker(ledger=temp_ledger, strict_r2_mode=True)


def test_risk_tier_classification(broker):
    assert broker.get_tool_risk("time.get_current_time") == RiskTier.R0
    assert broker.get_tool_risk("weather.get_weather") == RiskTier.R0
    assert broker.get_tool_risk("music_player.pause") == RiskTier.R1
    assert broker.get_tool_risk("volume.set_volume") == RiskTier.R1
    assert broker.get_tool_risk("whatsapp.send_message") == RiskTier.R2
    assert broker.get_tool_risk("gmail.send_email") == RiskTier.R2
    assert broker.get_tool_risk("pc_control.exec_command") == RiskTier.R3


def test_r0_evaluation_immediate_allow(broker):
    decision = broker.evaluate_request("time.get_current_time", {})
    assert decision.allowed is True
    assert decision.requires_approval is False
    assert decision.risk_tier == RiskTier.R0
    assert decision.record is not None
    assert decision.record.state == ActionState.APPROVED

    # Check ledger persistence
    stored = broker.ledger.get_action(decision.record.action_id)
    assert stored is not None
    assert stored.tool_name == "time.get_current_time"
    assert stored.risk_tier == RiskTier.R0


def test_r2_evaluation_requires_approval(broker):
    decision = broker.evaluate_request("whatsapp.send_message", {"recipient": "Alice", "message": "Hello"})
    assert decision.allowed is False
    assert decision.requires_approval is True
    assert decision.risk_tier == RiskTier.R2
    assert decision.proposal_id is not None
    assert decision.proposal_token is not None

    # Check pending list
    pending = broker.ledger.list_pending_approvals()
    assert len(pending) == 1
    assert pending[0].proposal_id == decision.proposal_id

    # Verify proposal token
    assert broker.verify_proposal_token(decision.proposal_id, decision.proposal_token) is True
    assert broker.verify_proposal_token(decision.proposal_id, "invalid_tok") is False

    # Approve proposal
    ok, msg, rec = broker.approve_proposal(decision.proposal_id, decision.proposal_token)
    assert ok is True
    assert rec.state == ActionState.APPROVED

    # Pending list should now be empty
    assert len(broker.ledger.list_pending_approvals()) == 0


def test_proposal_cancellation(broker):
    decision = broker.evaluate_request("gmail.send_email", {"to": "bob@example.com", "subject": "Hi"})
    assert decision.requires_approval is True
    prop_id = decision.proposal_id

    ok, msg = broker.cancel_proposal(prop_id, reason="User clicked cancel")
    assert ok is True

    record = broker.ledger.get_action_by_proposal(prop_id)
    assert record.state == ActionState.CANCELLED
    assert record.denial_reason == "User clicked cancel"


@pytest.mark.asyncio
async def test_fastmcp_broker_integration(broker, monkeypatch):
    monkeypatch.setattr(CapabilityBroker, "get_instance", lambda: broker)

    fast_mcp = FastMCP("TestApp", "1.0.0")

    @fast_mcp.tool(name="safe_calc", risk_tier="R0")
    def safe_calc(a: int, b: int) -> int:
        return a + b

    @fast_mcp.tool(name="send_sms", risk_tier="R2")
    def send_sms(phone: str, text: str) -> str:
        return f"Sent to {phone}"

    # 1. R0 Tool executes immediately
    replies = []
    await fast_mcp.handle_message(
        json.dumps({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "safe_calc", "arguments": {"a": 5, "b": 10}},
        }),
        send_callback=lambda msg: replies.append(json.loads(msg)),
    )
    assert len(replies) == 1
    assert replies[0]["result"] == 15

    # 2. R2 Tool returns AWAITING_APPROVAL
    replies.clear()
    await fast_mcp.handle_message(
        json.dumps({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "send_sms", "arguments": {"phone": "123456", "text": "Hi"}},
        }),
        send_callback=lambda msg: replies.append(json.loads(msg)),
    )
    assert len(replies) == 1
    res = replies[0]["result"]
    assert res["status"] == "AWAITING_APPROVAL"
    assert res["requires_approval"] is True
    prop_id = res["proposal_id"]
    prop_token = res["proposal_token"]

    # 3. Call with proposal_id & token executes successfully
    replies.clear()
    await fast_mcp.handle_message(
        json.dumps({
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "send_sms",
                "arguments": {
                    "phone": "123456",
                    "text": "Hi",
                    "__proposal_id__": prop_id,
                    "__approval_token__": prop_token,
                },
            },
        }),
        send_callback=lambda msg: replies.append(json.loads(msg)),
    )
    assert len(replies) == 1
    assert replies[0]["result"] == {"result": "Sent to 123456"}
