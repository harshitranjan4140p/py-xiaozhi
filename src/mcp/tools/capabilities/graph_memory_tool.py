"""MCP Tools for Knowledge GraphRAG and Temporal Associative Memory."""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, Optional

from src.logging import get_logger
from src.mcp.tooling import McpTool, PropertyList
from src.memory.knowledge_graph import KnowledgeGraphEngine

logger = get_logger()


def knowledge_graph_query(args: Optional[Dict[str, Any]] = None) -> str:
    """Query associative multi-hop connections and relationships for an entity.
    
    Call when answering associative questions (e.g., 'What did Alex mention?', 'What tools belong to project X?').
    """
    args = args or {}
    entity = args.get("entity") or args.get("name") or "User"
    depth = int(args.get("depth", 2))

    try:
        engine = KnowledgeGraphEngine.get_instance()
        paths = engine.multi_hop_query(entity, max_depth=depth)
        return json.dumps({"entity": entity, "connections": paths, "total_found": len(paths)}, ensure_ascii=False)
    except Exception as e:
        logger.error("Error in knowledge_graph_query: %s", e, exc_info=True)
        return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


def knowledge_graph_insert(args: Optional[Dict[str, Any]] = None) -> str:
    """Insert or link two entities with a typed relationship in the knowledge graph."""
    args = args or {}
    source = args.get("source")
    relation = args.get("relation") or "related_to"
    target = args.get("target")

    if not source or not target:
        return json.dumps({"status": "error", "message": "source and target entities are required"})

    try:
        engine = KnowledgeGraphEngine.get_instance()
        rel = engine.add_relation(source, relation, target)
        return json.dumps({"status": "success", "relation_id": rel.relation_id, "link": f"{source} -[{relation}]-> {target}"})
    except Exception as e:
        logger.error("Error in knowledge_graph_insert: %s", e, exc_info=True)
        return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


def register_graph_memory_tools(add_tool: Callable[[McpTool], None]) -> None:
    """Register Knowledge Graph tools in MCP Server."""
    props_q = PropertyList()
    props_q.add_property("entity", "string", "The root entity to traverse from")
    props_q.add_property("depth", "integer", "Max hop depth (default 2)")
    tool_q = McpTool(
        "knowledge_graph.query",
        "Query associative multi-hop entity connections and knowledge graph relations.",
        props_q,
        knowledge_graph_query,
    )
    add_tool(tool_q)

    props_i = PropertyList()
    props_i.add_property("source", "string", "Source entity name")
    props_i.add_property("relation", "string", "Relation type (e.g. 'prefers', 'works_on', 'recommended')")
    props_i.add_property("target", "string", "Target entity name")
    tool_i = McpTool(
        "knowledge_graph.insert",
        "Record or link two entities with a typed relationship in persistent knowledge graph.",
        props_i,
        knowledge_graph_insert,
    )
    add_tool(tool_i)
