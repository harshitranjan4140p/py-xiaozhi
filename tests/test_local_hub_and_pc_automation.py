"""Unit tests for Local Central MCP Hub, Everything search, file safeguards, and windows control."""

import json
import pytest
from pathlib import Path

from src.mcp.local_hub import LocalMcpHub
from src.mcp.tools.pc_access.service import PCService
from src.mcp.tools.windows_control.service import WindowsControlService
from src.mcp.tools.browser_access.service import BrowserAccessService
from src.mcp.tools.time_tools.service import TimerService


def test_local_mcp_hub_initialization():
    hub = LocalMcpHub(host="127.0.0.1", port=8765)
    status = hub.get_status()
    assert status["host"] == "127.0.0.1"
    assert status["port"] == 8765
    assert status["tool_count"] > 0

    tool_names = set(status["tools"])
    assert "self.windows.get_volume" in tool_names
    assert "self.windows.set_volume" in tool_names
    assert "self.windows.get_running_games" in tool_names
    assert "self.browser.open_url" in tool_names
    assert "self.browser.send_whatsapp_message" in tool_names
    assert "self.workflow.zip_and_share" in tool_names
    assert "self.files.everything_search" in tool_names
    assert "self.files.write_text" in tool_names
    assert "self.files.edit_text" in tool_names
    assert "self.files.delete_path" in tool_names
    assert "self.files.create_zip" in tool_names


def test_file_safeguards_verbal_confirmation(tmp_path):
    pc = PCService(roots=[str(tmp_path)])
    target_file = tmp_path / "test_doc.txt"

    # 1. Attempt write without verbal confirmation
    res_unconfirmed = json.loads(
        pc.write_text_payload(
            {"path": str(target_file), "content": "hello world", "confirmed": False}
        )
    )
    assert res_unconfirmed["status"] == "confirmation_required"
    assert not target_file.exists()

    # 2. Write with verbal confirmation
    res_confirmed = json.loads(
        pc.write_text_payload(
            {"path": str(target_file), "content": "hello world", "confirmed": True}
        )
    )
    assert res_confirmed["status"] == "success"
    assert target_file.read_text(encoding="utf-8") == "hello world"

    # 3. Attempt edit without confirmation
    res_edit_unconfirmed = json.loads(
        pc.edit_text_payload(
            {"path": str(target_file), "old_text": "hello", "new_text": "greetings", "confirmed": False}
        )
    )
    assert res_edit_unconfirmed["status"] == "confirmation_required"
    assert target_file.read_text(encoding="utf-8") == "hello world"

    # 4. Edit with confirmation
    res_edit_confirmed = json.loads(
        pc.edit_text_payload(
            {"path": str(target_file), "old_text": "hello", "new_text": "greetings", "confirmed": True}
        )
    )
    assert res_edit_confirmed["status"] == "success"
    assert target_file.read_text(encoding="utf-8") == "greetings world"

    # 5. Delete safeguard
    res_delete_unconfirmed = json.loads(
        pc.delete_path_payload({"path": str(target_file), "confirmed": False})
    )
    assert res_delete_unconfirmed["status"] == "confirmation_required"
    assert target_file.exists()

    res_delete_confirmed = json.loads(
        pc.delete_path_payload({"path": str(target_file), "confirmed": True})
    )
    assert res_delete_confirmed["status"] == "success"
    assert not target_file.exists()


def test_timer_conversational_callback():
    notified_labels = []

    def handle_notification(label: str):
        notified_labels.append(label)

    timer_svc = TimerService(notify_callback=handle_notification)
    res = json.loads(timer_svc.start_timer({"seconds": 1, "label": "Tea is ready"}))
    assert res["status"] == "started"
    assert "verbally" in res["notification"]

    # Trigger internal expiration directly to verify no popups and callback fired
    timer_svc._notify("Tea is ready")
    assert notified_labels == ["Tea is ready"]
    timer_svc.shutdown()


def test_zip_and_share_workflow(tmp_path):
    browser_svc = BrowserAccessService()
    test_dir = tmp_path / "my_project"
    test_dir.mkdir()
    (test_dir / "code.py").write_text("print('test')", encoding="utf-8")

    res = json.loads(
        browser_svc.zip_and_share_workflow_payload(
            {
                "source_path": str(test_dir),
                "contact_name": "Alice",
                "note": "Here are the files",
            }
        )
    )
    assert res["status"] == "success"
    assert Path(res["zip_created"]).exists()
    assert res["contact"] == "Alice"


def test_persistent_memory(tmp_path):
    from src.memory.memory_manager import MemoryManager
    from src.mcp.tools.memory.service import MemoryToolService

    mem_file = tmp_path / "test_memory.json"
    manager = MemoryManager(storage_path=mem_file)
    svc = MemoryToolService(manager=manager)

    # 1. Save memory
    save_res = json.loads(
        svc.save_memory_payload(
            {"content": "User prefers dark mode and Brave browser", "category": "preference"}
        )
    )
    assert save_res["status"] == "saved"
    mem_id = save_res["memory_id"]

    # 2. Recall memory
    recall_res = json.loads(
        svc.recall_memory_payload({"query": "dark mode"})
    )
    assert recall_res["found_count"] >= 1
    assert "dark mode" in recall_res["memories"][0]["content"]

    # 3. Persistence verification across new instance
    manager2 = MemoryManager(storage_path=mem_file)
    recalled = manager2.recall(query="dark mode")
    assert len(recalled) >= 1

    # 4. Forget memory
    forget_res = json.loads(svc.forget_memory_payload({"memory_id_or_content": mem_id}))
    assert forget_res["status"] == "forgotten"
    assert len(manager2.recall(query="dark mode")) == 0


def test_capabilities_overview():
    from src.mcp.tools.capabilities.register import get_capabilities_overview

    res = json.loads(get_capabilities_overview())
    assert "assistant_capabilities" in res
    assert "pc_and_hardware_control" in res["assistant_capabilities"]
    assert "browser_and_messaging" in res["assistant_capabilities"]
    assert "persistent_memory" in res["assistant_capabilities"]


def test_dialogue_history_and_last_command(tmp_path):
    from src.memory.memory_manager import MemoryManager
    from src.mcp.tools.memory.service import MemoryToolService

    mem_file = tmp_path / "test_memory.json"
    manager = MemoryManager(storage_path=mem_file)
    svc = MemoryToolService(manager=manager)

    manager.log_turn("user", "Play some jazz music on spotify")
    manager.log_turn("assistant", "Starting jazz on Spotify.")
    manager.log_turn("user", "What is the weather today?")

    # Check last command
    last_cmd_res = json.loads(svc.get_last_command_payload())
    assert last_cmd_res["status"] == "found"
    assert last_cmd_res["last_command"]["text"] == "What is the weather today?"

    # Check recent history
    hist_res = json.loads(svc.get_recent_history_payload({"limit": 5}))
    assert hist_res["total_turns"] == 3
    assert hist_res["history"][0]["text"] == "Play some jazz music on spotify"


def test_browser_interactive_tools():
    browser_svc = BrowserAccessService()
    dims = json.loads(browser_svc.get_screen_dimensions_payload())
    assert "screen_width" in dims or "status" in dims


def test_master_context_provider(tmp_path):
    from src.context.master_context import MasterContextProvider
    from src.mcp.tools.context.service import ContextToolService

    ctx_file = tmp_path / "master_context.md"
    ctx_file.write_text("# Test Context\n- Persona: Jarvis", encoding="utf-8")

    provider = MasterContextProvider(context_file=ctx_file)
    svc = ContextToolService(provider=provider)

    res = json.loads(svc.get_master_context_payload())
    assert res["status"] == "success"
    assert "Test Context" in res["master_context"]


def test_autonomous_memory_worker(tmp_path):
    from src.memory.autonomous_categorizer import AutonomousMemoryWorker
    from src.memory.memory_manager import MemoryManager

    mem_file = tmp_path / "test_mem.json"
    manager = MemoryManager(storage_path=mem_file)
    worker = AutonomousMemoryWorker(memory_manager=manager)

    manager.log_turn("user", "My friend Alice phone number is +1234567890")
    manager.log_turn("user", "My favorite browser is Brave and I love dark mode")

    new_facts = worker.sync_and_categorize()
    assert new_facts >= 1

    contacts = manager.recall(query="Alice", category="contacts")
    assert len(contacts) >= 1


def test_event_broadcaster():
    from src.mcp.event_broadcaster import EventBroadcaster

    received = []

    def mock_send(msg: str):
        received.append(msg)

    broadcaster = EventBroadcaster.get_instance()
    broadcaster.register_send_callback(mock_send)
    broadcaster.broadcast("Timer finished: Pasta is ready", event_type="TIMER_EXPIRED")

    assert len(received) == 1
    assert "Pasta is ready" in received[0]




