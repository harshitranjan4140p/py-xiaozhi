"""Tests for AutonomousTaskRunner, DeepAgentWorker, and Sub-Agent HUD Activity."""

import asyncio
import pytest
from unittest.mock import MagicMock, patch

from src.core.event_bus import EventBus, Events
from src.mcp.autonomous_task_runner import AutonomousTaskRunner
from src.mcp.deep_agent_worker import DeepAgentWorker
from src.ui.gui.models.main_model import MainModel
from src.memory.memory_manager import MemoryManager


@pytest.mark.asyncio
async def test_autonomous_task_runner_whatsapp():
    runner = AutonomousTaskRunner()
    steps = []

    with patch("src.mcp.tools.whatsapp_mudslide.service.MudslideWhatsAppService.is_logged_in", return_value=False):
        with patch("src.mcp.tools.browser_access.service.BrowserAccessService.whatsapp_send_payload") as mock_send:
            mock_send.return_value = '{"status": "success", "action": "opened_whatsapp_web"}'
            
            prompt = "Open WhatsApp Web in my browser, send a message to TestUserMock, and tell everything about me that he knows and himself, and message him that."
            result = await runner.execute_task(
                prompt=prompt,
                task_type="whatsapp",
                on_progress=lambda msg: steps.append(msg),
            )

            assert "Opened WhatsApp Web" in result or "sent" in result.lower()
            assert "TestUserMock" in result
            assert len(steps) >= 3
            mock_send.assert_called_once()
            args = mock_send.call_args[0][0]
            assert args["contact_name_or_phone"] == "TestUserMock"
            assert "Harshit" in args["message"] or "Ren" in args["message"]
            assert args["auto_send"] is True


@pytest.mark.asyncio
async def test_deep_agent_worker_live_activity():
    worker = DeepAgentWorker.get_instance()
    bus = EventBus()
    worker.set_event_bus(bus)

    main_model = MainModel()
    
    async def _on_activity(data):
        main_model.set_subagent_activity(
            data.get("state", "IDLE"),
            data.get("prompt", ""),
            data.get("step", ""),
            data.get("result", ""),
        )

    bus.on(Events.SUBAGENT_ACTIVITY, _on_activity)

    with patch("src.mcp.tools.whatsapp_mudslide.service.MudslideWhatsAppService.is_logged_in", return_value=False):
        with patch("src.mcp.tools.browser_access.service.BrowserAccessService.whatsapp_send_payload") as mock_send:
            mock_send.return_value = '{"status": "success"}'
            
            record = worker.submit_task(
                prompt="Send a WhatsApp message to TestUserMock saying hello",
                task_type="whatsapp",
            )
            
            # Wait for async task execution
            await asyncio.sleep(0.1)

            assert record["status"] == "completed"
            assert "TestUserMock" in main_model.subagentTask
            assert "Opened WhatsApp Web" in record["result"] or "sent" in record["result"].lower()
            assert main_model.subagentActive is False
