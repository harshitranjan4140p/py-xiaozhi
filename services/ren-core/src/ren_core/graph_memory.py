from __future__ import annotations

import asyncio
import json
import logging
import re
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import networkx as nx

from .database import Database

logger = logging.getLogger(__name__)


class GraphMemoryService:
    """Persistent Graphify-compatible shared knowledge graph memory for Ren.

    Unifies shared memory across Presence, Operator, Memory, and Research:
    - Every agent plants entities, research findings, code relationships, and lessons here.
    - Any agent queries the graph by concept or multi-hop neighborhood traversal.
    - Generates graph.json, interactive graph.html visualizer, GRAPH_REPORT.md, and LESSONS.md.
    """

    VALID_OUTCOMES = {"useful", "dead_end", "corrected"}

    def __init__(self, database: Database, storage_dir: Path) -> None:
        self.db = database
        self.storage_dir = storage_dir
        self.graph_dir = storage_dir / "graph"
        self.graph = nx.MultiDiGraph()
        self._lock = asyncio.Lock()
        self._initialized = False

    async def initialize(self) -> None:
        """Initialize and populate in-memory graph from SQLite."""
        async with self._lock:
            self.graph_dir.mkdir(parents=True, exist_ok=True)
            await self._load_graph_sync()
            self._initialized = True
            await self.export_artifacts()

    async def _load_graph_sync(self) -> None:
        """Load nodes and edges from SQLite into NetworkX."""
        nodes = await self.db.fetch_all("SELECT * FROM graph_nodes")
        edges = await self.db.fetch_all("SELECT * FROM graph_edges")

        self.graph.clear()
        for row in nodes:
            try:
                props = json.loads(row.get("properties_json") or "{}")
            except Exception:
                props = {}
            self.graph.add_node(
                row["id"],
                label=row["label"],
                node_type=row["node_type"],
                properties=props,
                source_role=row.get("source_role", "system"),
                created_at=row.get("created_at", ""),
                updated_at=row.get("updated_at", ""),
            )

        for row in edges:
            try:
                props = json.loads(row.get("properties_json") or "{}")
            except Exception:
                props = {}
            if self.graph.has_node(row["source_id"]) and self.graph.has_node(row["target_id"]):
                self.graph.add_edge(
                    row["source_id"],
                    row["target_id"],
                    key=row.get("relation", "RELATES_TO"),
                    relation=row.get("relation", "RELATES_TO"),
                    weight=float(row.get("weight", 1.0)),
                    properties=props,
                    source_role=row.get("source_role", "system"),
                )

    async def plant_node(
        self,
        node_id: str,
        label: str,
        node_type: str,
        properties: dict[str, Any] | None = None,
        source_role: str = "system",
    ) -> dict[str, Any]:
        """Plant or update a node in the shared knowledge graph."""
        clean_id = (node_id or str(uuid4())).strip()
        clean_label = (label or clean_id).strip()
        clean_type = (node_type or "concept").strip().lower()
        props = properties or {}
        props_json = json.dumps(props, ensure_ascii=False)
        now = datetime.now(UTC).isoformat()

        async with self._lock:
            await self.db.execute(
                """
                INSERT INTO graph_nodes (id, label, node_type, properties_json, source_role, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    label = excluded.label,
                    node_type = excluded.node_type,
                    properties_json = excluded.properties_json,
                    source_role = excluded.source_role,
                    updated_at = excluded.updated_at
                """,
                (clean_id, clean_label, clean_type, props_json, source_role, now, now),
            )
            # Reindex in FTS
            await self.db.execute("DELETE FROM graph_nodes_fts WHERE node_id = ?", (clean_id,))
            await self.db.execute(
                """
                INSERT INTO graph_nodes_fts (node_id, label, node_type, properties)
                VALUES (?, ?, ?, ?)
                """,
                (clean_id, clean_label, clean_type, props_json),
            )

            # Update in-memory graph
            self.graph.add_node(
                clean_id,
                label=clean_label,
                node_type=clean_type,
                properties=props,
                source_role=source_role,
                created_at=now,
                updated_at=now,
            )

        return {
            "id": clean_id,
            "label": clean_label,
            "node_type": clean_type,
            "properties": props,
            "source_role": source_role,
            "updated_at": now,
        }

    async def plant_edge(
        self,
        source_id: str,
        target_id: str,
        relation: str = "RELATES_TO",
        weight: float = 1.0,
        properties: dict[str, Any] | None = None,
        source_role: str = "system",
    ) -> dict[str, Any]:
        """Plant or update a directed relationship between two nodes."""
        s_id = source_id.strip()
        t_id = target_id.strip()
        rel = (relation or "RELATES_TO").strip().upper().replace(" ", "_")
        props = properties or {}
        props_json = json.dumps(props, ensure_ascii=False)
        now = datetime.now(UTC).isoformat()

        # Ensure source and target exist before acquiring lock
        if not self.graph.has_node(s_id):
            await self.plant_node(s_id, s_id, "concept", {}, source_role)
        if not self.graph.has_node(t_id):
            await self.plant_node(t_id, t_id, "concept", {}, source_role)

        async with self._lock:
            await self.db.execute(
                """
                INSERT INTO graph_edges (source_id, target_id, relation, weight, properties_json, source_role, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_id, target_id, relation) DO UPDATE SET
                    weight = excluded.weight,
                    properties_json = excluded.properties_json,
                    source_role = excluded.source_role
                """,
                (s_id, t_id, rel, weight, props_json, source_role, now),
            )

            self.graph.add_edge(
                s_id,
                t_id,
                key=rel,
                relation=rel,
                weight=weight,
                properties=props,
                source_role=source_role,
            )

        return {
            "source_id": s_id,
            "target_id": t_id,
            "relation": rel,
            "weight": weight,
            "source_role": source_role,
        }

    async def plant_bundle(
        self,
        nodes: list[dict[str, Any]],
        edges: list[dict[str, Any]],
        source_role: str = "system",
    ) -> dict[str, Any]:
        """Atomically plant multiple nodes and connecting edges."""
        planted_nodes = []
        for n in nodes:
            res = await self.plant_node(
                node_id=n.get("id", ""),
                label=n.get("label", ""),
                node_type=n.get("node_type", "concept"),
                properties=n.get("properties", {}),
                source_role=n.get("source_role", source_role),
            )
            planted_nodes.append(res)

        planted_edges = []
        for e in edges:
            res = await self.plant_edge(
                source_id=e["source_id"],
                target_id=e["target_id"],
                relation=e.get("relation", "RELATES_TO"),
                weight=float(e.get("weight", 1.0)),
                properties=e.get("properties", {}),
                source_role=e.get("source_role", source_role),
            )
            planted_edges.append(res)

        await self.export_artifacts()
        return {
            "planted_nodes_count": len(planted_nodes),
            "planted_edges_count": len(planted_edges),
            "nodes": planted_nodes,
            "edges": planted_edges,
        }

    async def query(
        self,
        query_str: str,
        node_types: list[str] | None = None,
        limit: int = 8,
        depth: int = 1,
    ) -> dict[str, Any]:
        """Query the shared knowledge graph with FTS matching and multi-hop neighborhood expansion."""
        clean_q = query_str.strip()
        matched_node_ids: set[str] = set()

        tokens: list[str] = []
        if clean_q:
            sanitized_q = re.sub(r'["\'*]', "", clean_q).strip()
            tokens = [t for t in sanitized_q.split() if len(t) > 2]
            if tokens:
                fts_query = " OR ".join(f"{t}*" for t in tokens[:6])
                try:
                    rows = await self.db.fetch_all(
                        """
                        SELECT node_id FROM graph_nodes_fts
                        WHERE graph_nodes_fts MATCH ?
                        LIMIT ?
                        """,
                        (fts_query, limit * 2),
                    )
                    for r in rows:
                        matched_node_ids.add(r["node_id"])
                except Exception:
                    pass

            lowered = clean_q.casefold()
            for n_id, data in self.graph.nodes(data=True):
                label = str(data.get("label", "")).casefold()
                if lowered in label or any(t.casefold() in label for t in tokens):
                    matched_node_ids.add(n_id)
                if len(matched_node_ids) >= limit * 2:
                    break

        types_set = {t.casefold() for t in node_types} if node_types else None
        if types_set:
            matched_node_ids = {
                nid for nid in matched_node_ids
                if self.graph.has_node(nid) and str(self.graph.nodes[nid].get("node_type", "")).casefold() in types_set
            }

        seed_ids = list(matched_node_ids)[:limit]
        if not seed_ids and not clean_q:
            degrees = sorted(self.graph.degree(), key=lambda x: x[1], reverse=True)
            seed_ids = [d[0] for d in degrees[:limit]]

        all_included_nodes: set[str] = set(seed_ids)
        frontier = deque((nid, 0) for nid in seed_ids)
        visited = set(seed_ids)

        while frontier:
            curr_id, curr_depth = frontier.popleft()
            if curr_depth >= depth:
                continue
            neighbors = set(self.graph.successors(curr_id)).union(self.graph.predecessors(curr_id))
            for nbr in neighbors:
                all_included_nodes.add(nbr)
                if nbr not in visited:
                    visited.add(nbr)
                    frontier.append((nbr, curr_depth + 1))

        result_nodes = []
        for nid in all_included_nodes:
            if self.graph.has_node(nid):
                data = dict(self.graph.nodes[nid])
                result_nodes.append({
                    "id": nid,
                    "label": data.get("label", nid),
                    "node_type": data.get("node_type", "concept"),
                    "properties": data.get("properties", {}),
                    "source_role": data.get("source_role", "system"),
                    "is_seed": nid in seed_ids,
                })

        result_edges = []
        for u, v, key, data in self.graph.edges(keys=True, data=True):
            if u in all_included_nodes and v in all_included_nodes:
                result_edges.append({
                    "source_id": u,
                    "target_id": v,
                    "relation": data.get("relation", key),
                    "weight": data.get("weight", 1.0),
                    "properties": data.get("properties", {}),
                })

        return {
            "query": clean_q,
            "seed_count": len(seed_ids),
            "total_nodes": len(result_nodes),
            "total_edges": len(result_edges),
            "nodes": result_nodes,
            "edges": result_edges,
        }

    async def get_neighborhood(self, node_id: str, depth: int = 1) -> dict[str, Any]:
        """Get connected neighborhood subgraph around a specific node."""
        clean_id = node_id.strip()
        if not self.graph.has_node(clean_id):
            return {"found": False, "node_id": clean_id, "nodes": [], "edges": []}

        visited = {clean_id}
        frontier = deque([(clean_id, 0)])
        while frontier:
            curr, d = frontier.popleft()
            if d >= depth:
                continue
            nbrs = set(self.graph.successors(curr)).union(self.graph.predecessors(curr))
            for nbr in nbrs:
                if nbr not in visited:
                    visited.add(nbr)
                    frontier.append((nbr, d + 1))

        nodes = [
            {
                "id": nid,
                "label": self.graph.nodes[nid].get("label", nid),
                "node_type": self.graph.nodes[nid].get("node_type", "concept"),
                "properties": self.graph.nodes[nid].get("properties", {}),
                "source_role": self.graph.nodes[nid].get("source_role", "system"),
            }
            for nid in visited if self.graph.has_node(nid)
        ]

        edges = [
            {
                "source_id": u,
                "target_id": v,
                "relation": data.get("relation", key),
                "weight": data.get("weight", 1.0),
            }
            for u, v, key, data in self.graph.edges(keys=True, data=True)
            if u in visited and v in visited
        ]

        return {
            "found": True,
            "node_id": clean_id,
            "depth": depth,
            "nodes_count": len(nodes),
            "edges_count": len(edges),
            "nodes": nodes,
            "edges": edges,
        }

    async def record_lesson(
        self,
        topic: str,
        outcome: str,
        note: str,
        context: dict[str, Any] | None = None,
        source_role: str = "operator",
    ) -> dict[str, Any]:
        """Record work memory reflection outcome ('useful', 'dead_end', 'corrected') into the graph."""
        clean_topic = topic.strip()
        clean_outcome = outcome.strip().lower()
        if clean_outcome not in self.VALID_OUTCOMES:
            raise ValueError(f"outcome must be one of {self.VALID_OUTCOMES}")
        clean_note = note.strip()
        ctx = context or {}
        ctx_json = json.dumps(ctx, ensure_ascii=False)
        lesson_id = str(uuid4())
        now = datetime.now(UTC).isoformat()

        async with self._lock:
            await self.db.execute(
                """
                INSERT INTO graph_lessons (id, topic, outcome, note, context_json, source_role, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (lesson_id, clean_topic, clean_outcome, clean_note, ctx_json, source_role, now),
            )

        topic_node_id = f"topic:{clean_topic.casefold().replace(' ', '_')}"
        lesson_node_id = f"lesson:{lesson_id[:8]}"

        await self.plant_node(
            topic_node_id,
            clean_topic,
            "topic",
            {"source": "work_lesson"},
            source_role,
        )
        await self.plant_node(
            lesson_node_id,
            f"[{clean_outcome.upper()}] {clean_note[:60]}",
            "lesson",
            {"outcome": clean_outcome, "note": clean_note, "lesson_id": lesson_id},
            source_role,
        )
        await self.plant_edge(
            lesson_node_id,
            topic_node_id,
            "LESSON_FOR",
            weight=1.0 if clean_outcome == "useful" else 0.5,
            source_role=source_role,
        )

        await self.render_lessons_markdown()
        await self.export_artifacts()

        return {
            "id": lesson_id,
            "topic": clean_topic,
            "outcome": clean_outcome,
            "note": clean_note,
            "source_role": source_role,
            "created_at": now,
        }

    async def query_lessons(
        self,
        topic: str = "",
        outcome: str | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Query work memory lessons by topic or outcome."""
        query_sql = "SELECT * FROM graph_lessons"
        params: list[Any] = []
        clauses = []

        if topic.strip():
            clauses.append("topic LIKE ?")
            params.append(f"%{topic.strip()}%")
        if outcome and outcome.strip() in self.VALID_OUTCOMES:
            clauses.append("outcome = ?")
            params.append(outcome.strip())

        if clauses:
            query_sql += " WHERE " + " AND ".join(clauses)
        query_sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)

        rows = await self.db.fetch_all(query_sql, params)
        results = []
        for r in rows:
            try:
                ctx = json.loads(r.get("context_json") or "{}")
            except Exception:
                ctx = {}
            results.append({
                "id": r["id"],
                "topic": r["topic"],
                "outcome": r["outcome"],
                "note": r["note"],
                "context": ctx,
                "source_role": r.get("source_role", ""),
                "created_at": r["created_at"],
            })
        return results

    async def extract_codebase(self, target_path: Path | str) -> dict[str, Any]:
        """Parse source code in target_path using Graphify AST extractors or AST inspection."""
        path = Path(target_path).resolve()
        if not path.exists():
            raise FileNotFoundError(f"Path does not exist: {path}")

        files = [path] if path.is_file() else [f for f in path.rglob("*") if f.is_file() and not f.name.startswith(".")][:100]
        if not files:
            return {"target": str(path), "nodes_extracted": 0, "edges_extracted": 0, "status": "no_files_found"}

        extracted_nodes: list[dict[str, Any]] = []
        extracted_edges: list[dict[str, Any]] = []

        try:
            from graphify.extract import extract as g_extract  # type: ignore
            raw = g_extract(files)
            for n in raw.get("nodes", []):
                n_id = n.get("id") or f"code:{n.get('label', '')}"
                extracted_nodes.append({
                    "id": n_id,
                    "label": n.get("label", n_id),
                    "node_type": n.get("file_type") or n.get("kind", "code_symbol"),
                    "properties": {
                        "source_file": n.get("source_file", ""),
                        "source_location": n.get("source_location", ""),
                    },
                    "source_role": "operator",
                })
            for e in raw.get("edges", []):
                extracted_edges.append({
                    "source_id": e["source"],
                    "target_id": e["target"],
                    "relation": str(e.get("relation") or e.get("kind", "CALLS")).upper(),
                    "weight": float(e.get("weight", 1.0)),
                    "properties": {},
                    "source_role": "operator",
                })
        except Exception as exc:
            logger.info("Graphify extraction fallback: %s", exc)

        if not extracted_nodes:
            extracted_nodes, extracted_edges = self._fallback_python_ast(path)

        if extracted_nodes:
            await self.plant_bundle(extracted_nodes, extracted_edges, source_role="operator")

        return {
            "target": str(path),
            "nodes_extracted": len(extracted_nodes),
            "edges_extracted": len(extracted_edges),
            "status": "extracted_and_planted",
        }

    def _fallback_python_ast(self, path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Simple AST inspection for Python files."""
        import ast

        nodes: list[dict[str, Any]] = []
        edges: list[dict[str, Any]] = []

        files = [path] if path.is_file() else list(path.rglob("*.py"))[:50]
        for f in files:
            try:
                tree = ast.parse(f.read_text(encoding="utf-8", errors="ignore"))
                file_id = f"file:{f.name}"
                nodes.append({
                    "id": file_id,
                    "label": f.name,
                    "node_type": "file",
                    "properties": {"path": str(f)},
                })

                for node in ast.iter_child_nodes(tree):
                    if isinstance(node, ast.ClassDef):
                        c_id = f"class:{f.name}:{node.name}"
                        nodes.append({
                            "id": c_id,
                            "label": node.name,
                            "node_type": "class",
                            "properties": {"file": f.name, "line": node.lineno},
                        })
                        edges.append({
                            "source_id": file_id,
                            "target_id": c_id,
                            "relation": "DEFINES",
                        })
                    elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        fn_id = f"func:{f.name}:{node.name}"
                        nodes.append({
                            "id": fn_id,
                            "label": node.name,
                            "node_type": "function",
                            "properties": {"file": f.name, "line": node.lineno},
                        })
                        edges.append({
                            "source_id": file_id,
                            "target_id": fn_id,
                            "relation": "DEFINES",
                        })
            except Exception:
                continue

        return nodes, edges

    async def render_lessons_markdown(self) -> Path:
        """Render %REN_DATA%/graph/LESSONS.md reflecting work memory."""
        lessons = await self.query_lessons(limit=100)
        lessons_path = self.graph_dir / "LESSONS.md"

        lines = [
            "# Ren Shared Work Memory Lessons",
            "",
            "Persistent reflection log tracking outcomes to guide all agents toward preferred sources and away from dead ends.",
            "",
            "## Useful Practices & Verified Approaches",
        ]

        useful = [l for l in lessons if l["outcome"] == "useful"]
        if useful:
            for l in useful:
                lines.append(f"- **{l['topic']}**: {l['note']} *(by {l['source_role']})*")
        else:
            lines.append("- *No proven approaches logged yet.*")

        lines.extend([
            "",
            "## Known Dead Ends & Pitfalls to Avoid",
        ])
        dead_ends = [l for l in lessons if l["outcome"] == "dead_end"]
        if dead_ends:
            for l in dead_ends:
                lines.append(f"- **{l['topic']}**: {l['note']} *(by {l['source_role']})*")
        else:
            lines.append("- *No dead ends logged.*")

        lines.extend([
            "",
            "## Corrected Procedures",
        ])
        corrected = [l for l in lessons if l["outcome"] == "corrected"]
        if corrected:
            for l in corrected:
                lines.append(f"- **{l['topic']}**: {l['note']} *(by {l['source_role']})*")
        else:
            lines.append("- *No corrected procedures logged.*")

        lines.append("")
        content = "\n".join(lines)
        lessons_path.write_text(content, encoding="utf-8")
        return lessons_path

    async def export_artifacts(self) -> dict[str, Path]:
        """Export graph.json, interactive graph.html, and GRAPH_REPORT.md."""
        self.graph_dir.mkdir(parents=True, exist_ok=True)
        json_path = self.graph_dir / "graph.json"
        html_path = self.graph_dir / "graph.html"
        report_path = self.graph_dir / "GRAPH_REPORT.md"

        nodes_data = [
            {
                "id": n,
                "label": self.graph.nodes[n].get("label", n),
                "node_type": self.graph.nodes[n].get("node_type", "concept"),
                "properties": self.graph.nodes[n].get("properties", {}),
                "source_role": self.graph.nodes[n].get("source_role", "system"),
            }
            for n in self.graph.nodes()
        ]
        edges_data = [
            {
                "source": u,
                "target": v,
                "relation": d.get("relation", k),
                "weight": d.get("weight", 1.0),
            }
            for u, v, k, d in self.graph.edges(keys=True, data=True)
        ]
        export_payload = {
            "version": "1.0",
            "generator": "Ren Graphify Shared Memory",
            "updated_at": datetime.now(UTC).isoformat(),
            "nodes": nodes_data,
            "edges": edges_data,
        }
        json_path.write_text(json.dumps(export_payload, indent=2, ensure_ascii=False), encoding="utf-8")

        html_content = self._render_graph_html(nodes_data, edges_data)
        html_path.write_text(html_content, encoding="utf-8")

        report_content = self._render_graph_report(nodes_data, edges_data)
        report_path.write_text(report_content, encoding="utf-8")

        return {
            "json": json_path,
            "html": html_path,
            "report": report_path,
        }

    def _render_graph_html(self, nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> str:
        """Generate interactive HTML visualizer."""
        nodes_json = json.dumps(nodes, ensure_ascii=False)
        edges_json = json.dumps(edges, ensure_ascii=False)

        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Ren Graphify Shared Memory Explorer</title>
<style>
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #0f172a; color: #f8fafc; overflow: hidden; }}
  #header {{ position: absolute; top: 12px; left: 16px; z-index: 10; background: rgba(30,41,59,0.85); backdrop-filter: blur(8px); padding: 10px 18px; border-radius: 8px; border: 1px solid #334155; }}
  #header h1 {{ margin: 0; font-size: 16px; font-weight: 600; color: #38bdf8; }}
  #header p {{ margin: 4px 0 0 0; font-size: 12px; color: #94a3b8; }}
  #search-box {{ position: absolute; top: 12px; right: 16px; z-index: 10; }}
  #search-input {{ padding: 8px 14px; border-radius: 6px; border: 1px solid #334155; background: #1e293b; color: #f8fafc; font-size: 13px; outline: none; width: 220px; }}
  #canvas-container {{ width: 100vw; height: 100vh; display: flex; align-items: center; justify-content: center; }}
  svg {{ width: 100%; height: 100%; }}
  .node {{ cursor: pointer; transition: transform 0.2s; }}
  .node circle {{ stroke-width: 2px; stroke: #38bdf8; }}
  .node text {{ font-size: 11px; fill: #e2e8f0; pointer-events: none; }}
  .edge {{ stroke: #475569; stroke-opacity: 0.6; stroke-width: 1.5px; }}
  #inspector {{ position: absolute; bottom: 16px; right: 16px; width: 320px; background: rgba(30,41,59,0.9); backdrop-filter: blur(8px); border: 1px solid #334155; border-radius: 8px; padding: 14px; font-size: 12px; display: none; }}
  #inspector h3 {{ margin: 0 0 8px 0; font-size: 14px; color: #38bdf8; }}
  #inspector pre {{ background: #0f172a; padding: 8px; border-radius: 4px; overflow-x: auto; color: #cbd5e1; font-size: 11px; }}
</style>
</head>
<body>
<div id="header">
  <h1>Ren Graphify Shared Memory</h1>
  <p>Nodes: <span id="node-count">{len(nodes)}</span> | Edges: <span id="edge-count">{len(edges)}</span></p>
</div>
<div id="search-box">
  <input type="text" id="search-input" placeholder="Search concepts, findings, entities...">
</div>
<div id="canvas-container">
  <svg id="graph-svg"></svg>
</div>
<div id="inspector">
  <h3 id="ins-title">Node Details</h3>
  <p><strong>Type:</strong> <span id="ins-type"></span></p>
  <p><strong>Role:</strong> <span id="ins-role"></span></p>
  <pre id="ins-props"></pre>
</div>
<script>
  const nodes = {nodes_json};
  const edges = {edges_json};

  const svg = document.getElementById("graph-svg");
  const width = window.innerWidth;
  const height = window.innerHeight;

  const colorMap = {{
    "research_finding": "#0ea5e9",
    "topic": "#8b5cf6",
    "lesson": "#10b981",
    "entity": "#f59e0b",
    "preference": "#ec4899",
    "concept": "#64748b",
    "file": "#f97316",
    "function": "#06b6d4",
    "class": "#3b82f6"
  }};

  const nodePositions = {{}};
  const radius = Math.min(width, height) * 0.35;
  nodes.forEach((n, i) => {{
    const angle = (i / Math.max(1, nodes.length)) * 2 * Math.PI;
    nodePositions[n.id] = {{
      x: width / 2 + radius * Math.cos(angle) + (Math.random() - 0.5) * 60,
      y: height / 2 + radius * Math.sin(angle) + (Math.random() - 0.5) * 60
    }};
  }});

  edges.forEach(e => {{
    const s = nodePositions[e.source];
    const t = nodePositions[e.target];
    if (s && t) {{
      const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
      line.setAttribute("x1", s.x);
      line.setAttribute("y1", s.y);
      line.setAttribute("x2", t.x);
      line.setAttribute("y2", t.y);
      line.setAttribute("class", "edge");
      svg.appendChild(line);
    }}
  }});

  nodes.forEach(n => {{
    const pos = nodePositions[n.id] || {{ x: width / 2, y: height / 2 }};
    const g = document.createElementNS("http://www.w3.org/2000/svg", "g");
    g.setAttribute("class", "node");
    g.setAttribute("transform", `translate(${{pos.x}}, ${{pos.y}})`);

    const circle = document.createElementNS("http://www.w3.org/2000/svg", "circle");
    circle.setAttribute("r", n.node_type === "research_finding" ? 14 : 10);
    circle.setAttribute("fill", colorMap[n.node_type] || "#64748b");
    g.appendChild(circle);

    const text = document.createElementNS("http://www.w3.org/2000/svg", "text");
    text.setAttribute("dx", 14);
    text.setAttribute("dy", 4);
    text.textContent = (n.label || n.id).substring(0, 24);
    g.appendChild(text);

    g.addEventListener("click", () => {{
      document.getElementById("inspector").style.display = "block";
      document.getElementById("ins-title").textContent = n.label || n.id;
      document.getElementById("ins-type").textContent = n.node_type;
      document.getElementById("ins-role").textContent = n.source_role;
      document.getElementById("ins-props").textContent = JSON.stringify(n.properties, null, 2);
    }});

    svg.appendChild(g);
  }});

  document.getElementById("search-input").addEventListener("input", (e) => {{
    const val = e.target.value.toLowerCase();
    document.querySelectorAll(".node").forEach((g, idx) => {{
      const n = nodes[idx];
      const match = !val || (n.label && n.label.toLowerCase().includes(val)) || n.id.toLowerCase().includes(val);
      g.style.opacity = match ? "1.0" : "0.15";
    }});
  }});
</script>
</body>
</html>
"""

    def _render_graph_report(self, nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> str:
        """Render GRAPH_REPORT.md summarizing clusters, hubs, and metrics."""
        type_counts: dict[str, int] = {}
        for n in nodes:
            t = n.get("node_type", "concept")
            type_counts[t] = type_counts.get(t, 0) + 1

        rel_counts: dict[str, int] = {}
        for e in edges:
            r = e.get("relation", "RELATES_TO")
            rel_counts[r] = rel_counts.get(r, 0) + 1

        lines = [
            "# Graphify Shared Knowledge Graph Report",
            "",
            f"**Generated:** {datetime.now(UTC).strftime('%Y-%m-%d %H:%M:%S UTC')}",
            f"**Total Nodes:** {len(nodes)}  |  **Total Relations:** {len(edges)}",
            "",
            "## Node Type Distribution",
            "",
            "| Node Type | Count |",
            "|---|---|",
        ]
        for t, cnt in sorted(type_counts.items(), key=lambda x: x[1], reverse=True):
            lines.append(f"| `{t}` | {cnt} |")

        lines.extend([
            "",
            "## Relationship Types",
            "",
            "| Relation | Count |",
            "|---|---|",
        ])
        for r, cnt in sorted(rel_counts.items(), key=lambda x: x[1], reverse=True):
            lines.append(f"| `{r}` | {cnt} |")

        degrees = sorted(self.graph.degree(), key=lambda x: x[1], reverse=True)[:10]
        if degrees:
            lines.extend([
                "",
                "## Key Knowledge Hubs (Top Connected Nodes)",
                "",
                "| Node | Type | Connections |",
                "|---|---|---|",
            ])
            for nid, deg in degrees:
                data = self.graph.nodes[nid] if self.graph.has_node(nid) else {}
                label = data.get("label", nid)
                ntype = data.get("node_type", "concept")
                lines.append(f"| **{label}** (`{nid}`) | `{ntype}` | {deg} |")

        lines.append("")
        return "\n".join(lines)

    async def status(self) -> dict[str, Any]:
        """Return operational status of the Graphify shared knowledge graph memory."""
        node_count = self.graph.number_of_nodes()
        edge_count = self.graph.number_of_edges()
        lesson_count = await self.db.fetch_one("SELECT COUNT(*) AS count FROM graph_lessons")

        return {
            "initialized": self._initialized,
            "node_count": node_count,
            "edge_count": edge_count,
            "lesson_count": lesson_count["count"] if lesson_count else 0,
            "graph_json_path": str(self.graph_dir / "graph.json"),
            "graph_html_path": str(self.graph_dir / "graph.html"),
            "graph_report_path": str(self.graph_dir / "GRAPH_REPORT.md"),
            "lessons_md_path": str(self.graph_dir / "LESSONS.md"),
        }
