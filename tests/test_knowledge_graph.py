"""Tests for Knowledge GraphRAG and Temporal Episodic Indexing."""

import json
import pytest
from pathlib import Path

from src.memory.knowledge_graph import KnowledgeGraphEngine
from src.mcp.tools.capabilities.graph_memory_tool import knowledge_graph_query, knowledge_graph_insert


@pytest.fixture
def temp_graph(tmp_path):
    db_file = tmp_path / "test_knowledge_graph.sqlite3"
    return KnowledgeGraphEngine(db_path=db_file)


def test_entity_upsert_and_attributes(temp_graph):
    ent1 = temp_graph.upsert_entity("Alex", entity_type="person", attributes={"role": "Senior Engineer"})
    assert ent1.name == "Alex"
    assert ent1.attributes["role"] == "Senior Engineer"

    # Update with more attributes
    ent2 = temp_graph.upsert_entity("Alex", attributes={"team": "AI Platform"})
    assert ent2.entity_id == ent1.entity_id
    assert ent2.attributes["role"] == "Senior Engineer"
    assert ent2.attributes["team"] == "AI Platform"


def test_multi_hop_traversal(temp_graph):
    # Setup knowledge graph links:
    # User -[works_on]-> RenAI -[uses]-> FastMCP -[developed_by]-> Anthropic
    temp_graph.add_relation("User", "works_on", "RenAI")
    temp_graph.add_relation("RenAI", "uses", "FastMCP")
    temp_graph.add_relation("FastMCP", "developed_by", "Anthropic")

    # 1. Hop depth 1
    paths_depth_1 = temp_graph.multi_hop_query("User", max_depth=1)
    assert len(paths_depth_1) == 1
    assert paths_depth_1[0]["target"] == "RenAI"

    # 2. Hop depth 2 (should find RenAI and FastMCP)
    paths_depth_2 = temp_graph.multi_hop_query("User", max_depth=2)
    targets_depth_2 = [p["target"] for p in paths_depth_2]
    assert "RenAI" in targets_depth_2
    assert "FastMCP" in targets_depth_2


def test_temporal_episode_recording(temp_graph):
    ep = temp_graph.record_episode(
        topic="Database Migration Meeting",
        summary="Alex recommended SQLite WAL mode for the primary storage vault",
        entity_names=["Alex", "SQLite", "WAL_mode"],
    )
    assert ep.topic == "Database Migration Meeting"
    assert len(ep.linked_entity_ids) == 3

    timeline = temp_graph.get_timeline(limit=5)
    assert len(timeline) == 1
    assert timeline[0]["topic"] == "Database Migration Meeting"


def test_graph_mcp_tools(temp_graph, monkeypatch):
    monkeypatch.setattr(KnowledgeGraphEngine, "get_instance", lambda: temp_graph)

    # Insert relation via tool
    ins_res = knowledge_graph_insert({"source": "Harshit", "relation": "founded", "target": "Antigravity"})
    data_ins = json.loads(ins_res)
    assert data_ins["status"] == "success"

    # Query via tool
    q_res = knowledge_graph_query({"entity": "Harshit", "depth": 1})
    data_q = json.loads(q_res)
    assert data_q["total_found"] == 1
    assert data_q["connections"][0]["target"] == "Antigravity"
