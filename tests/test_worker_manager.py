"""Unit tests for WorkerTaskManager and Option C background worker tools."""

import asyncio
import json
from unittest.mock import AsyncMock, patch

import pytest

from src.core.worker_manager import BackgroundTask, TaskStatus, WorkerTaskManager
from src.mcp.fast_mcp import FastMCP
from src.mcp.tools.background_worker.register import register_background_worker_tools


@pytest.mark.asyncio
async def test_worker_task_manager_spawn_and_complete():
    mgr = WorkerTaskManager()

    with patch("src.mcp.autonomous_task_runner.AutonomousTaskRunner.execute_task", new_callable=AsyncMock) as mock_exec:
        mock_exec.return_value = "Mock task execution succeeded"

        task = mgr.spawn_task(prompt="Search Amazon for wireless mechanical keyboards", task_type="browser")
        assert task.task_id.startswith("task_")
        assert task.task_type == "browser"

        # Wait briefly for async execution to finish
        for _ in range(10):
            if task.status == TaskStatus.COMPLETED:
                break
            await asyncio.sleep(0.05)

        assert task.status == TaskStatus.COMPLETED
        assert task.result == "Mock task execution succeeded"


def test_worker_task_manager_list_and_get():
    mgr = WorkerTaskManager()
    with patch("src.mcp.autonomous_task_runner.AutonomousTaskRunner.execute_task", new_callable=AsyncMock):
        t1 = mgr.spawn_task(prompt="Test Task 1", task_type="general")

        fetched = mgr.get_task(t1.task_id)
        assert fetched is not None
        assert fetched.prompt == "Test Task 1"

        task_list = mgr.list_tasks(limit=5)
        assert len(task_list) >= 1
        assert any(t["task_id"] == t1.task_id for t in task_list)


def test_worker_fastmcp_tools_registration():
    fast_mcp = FastMCP()
    register_background_worker_tools(fast_mcp.add_tool_instance)

    assert "self.worker.run_task" in fast_mcp.tools
    assert "self.worker.get_task_status" in fast_mcp.tools
    assert "self.worker.list_active_tasks" in fast_mcp.tools
    assert "self.worker.cancel_task" in fast_mcp.tools


@pytest.mark.asyncio
async def test_worker_fastmcp_run_task_payload():
    fast_mcp = FastMCP()
    register_background_worker_tools(fast_mcp.add_tool_instance)

    with patch("src.mcp.autonomous_task_runner.AutonomousTaskRunner.execute_task", new_callable=AsyncMock):
        tool = fast_mcp.tools["self.worker.run_task"]
        res_raw = await tool.call({"task_description": "Send screenshot to Sid on WhatsApp", "task_type": "whatsapp"})
        rpc_obj = json.loads(res_raw)
        inner_json = json.loads(rpc_obj["content"][0]["text"])

        assert inner_json["status"] == "spawned"
        assert "task_id" in inner_json
        assert inner_json["task_type"] == "whatsapp"
