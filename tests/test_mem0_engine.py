"""Unit test suite for the Mem0 Cognitive Engine and MemoryManager."""

import pytest
from src.memory.mem0_engine import Mem0Engine
from src.memory.memory_manager import MemoryManager
from src.memory.autonomous_categorizer import AutonomousMemoryWorker


def test_mem0_engine_crud(tmp_path):
    """Test basic Add, Search, and Delete in Mem0Engine."""
    engine = Mem0Engine(storage_dir=tmp_path)

    # 1. Add memory
    entry = engine.add_memory(
        content="User drives a Tesla Model 3 and loves dark roast coffee.",
        user_id="user_1",
        category="user_preferences",
    )
    assert entry["id"] is not None
    assert entry["content"] == "User drives a Tesla Model 3 and loves dark roast coffee."

    # 2. Semantic search
    results = engine.search("coffee preferences", user_id="user_1")
    assert len(results) >= 1
    assert "coffee" in results[0]["content"]

    # 3. Get all
    all_mems = engine.get_all(user_id="user_1")
    assert len(all_mems) == 1

    # 4. Delete
    deleted = engine.delete(entry["id"], user_id="user_1")
    assert deleted is True
    assert len(engine.get_all(user_id="user_1")) == 0


def test_mem0_fact_consolidation(tmp_path):
    """Test autonomous consolidation of conversational turns into structured memories."""
    engine = Mem0Engine(storage_dir=tmp_path)

    turns = [
        {"role": "user", "text": "I prefer using Brave browser for web automation."},
        {"role": "assistant", "text": "Understood, Sir. I will default to Brave."},
        {"role": "user", "text": "My brother Alex's phone number is +1234567890."},
    ]

    count = engine.consolidate_conversation_turns(turns, user_id="user_1")
    assert count == 2

    brave_mems = engine.search("browser", user_id="user_1")
    assert len(brave_mems) >= 1
    assert "Brave" in brave_mems[0]["content"]

    alex_mems = engine.search("Alex phone", user_id="user_1")
    assert len(alex_mems) >= 1
    assert "Alex" in alex_mems[0]["content"]


def test_memory_manager_integration(tmp_path):
    """Test MemoryManager facade over Mem0Engine."""
    mgr = MemoryManager(storage_path=tmp_path / "persistent_memory.json")

    # Turn logging
    mgr.log_turn("user", "Hello Ren!")
    mgr.log_turn("assistant", "Greetings, Sir.")
    assert len(mgr.get_recent_history(5)) == 2
    assert mgr.get_last_command()["text"] == "Hello Ren!"

    # Remember & Recall
    mgr.remember("Project directory is D:/Ren Ai", category="dev_projects")
    results = mgr.recall("project directory")
    assert len(results) >= 1
    assert "D:/Ren Ai" in results[0]["content"]

    # Context summary
    summary = mgr.get_context_summary("project")
    assert len(summary["recent_dialogue_turns"]) == 2
    assert len(summary["stored_facts_and_preferences"]) >= 1
