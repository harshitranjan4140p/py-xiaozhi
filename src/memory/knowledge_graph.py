"""Knowledge GraphRAG & Temporal Episodic Memory Engine for Ren AI.

Maintains an entity-relationship graph in SQLite, supporting multi-hop associative recall
(e.g., "Find all tools recommended by Alex last week") and temporal chronological querying.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from src.logging import get_logger

logger = get_logger()


@dataclass
class GraphEntity:
    entity_id: str
    name: str
    entity_type: str  # 'person', 'project', 'tool', 'preference', 'topic', 'location'
    attributes: Dict[str, Any] = field(default_factory=dict)
    created_at_ms: int = field(default_factory=lambda: int(time.time() * 1000))
    updated_at_ms: int = field(default_factory=lambda: int(time.time() * 1000))


@dataclass
class GraphRelation:
    relation_id: str
    source_id: str
    relation_type: str  # 'works_on', 'prefers', 'recommended', 'friends_with', 'part_of', 'created'
    target_id: str
    confidence: float = 1.0
    valid_from_ms: int = field(default_factory=lambda: int(time.time() * 1000))
    valid_to_ms: Optional[int] = None
    provenance: str = "conversation"


@dataclass
class TemporalEpisode:
    episode_id: str
    timestamp_ms: int
    topic: str
    summary: str
    linked_entity_ids: List[str] = field(default_factory=list)


class KnowledgeGraphEngine:
    """ACID SQLite Knowledge Graph with Multi-Hop Associative Recall."""

    _instance: Optional[KnowledgeGraphEngine] = None
    _instance_lock = threading.Lock()

    def __init__(self, db_path: Optional[Path | str] = None) -> None:
        if db_path:
            self._db_path = Path(db_path)
        else:
            runtime_dir = Path.cwd() / ".runtime"
            runtime_dir.mkdir(parents=True, exist_ok=True)
            self._db_path = runtime_dir / "knowledge_graph.sqlite3"

        self._lock = threading.RLock()
        self._init_db()

    @classmethod
    def get_instance(cls) -> KnowledgeGraphEngine:
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = KnowledgeGraphEngine()
            return cls._instance

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), timeout=10.0)
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            with self._get_connection() as conn:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS graph_entities (
                        entity_id TEXT PRIMARY KEY,
                        name TEXT UNIQUE NOT NULL,
                        entity_type TEXT NOT NULL,
                        attributes_json TEXT NOT NULL,
                        created_at_ms INTEGER NOT NULL,
                        updated_at_ms INTEGER NOT NULL
                    );
                """)
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS graph_relations (
                        relation_id TEXT PRIMARY KEY,
                        source_id TEXT NOT NULL,
                        relation_type TEXT NOT NULL,
                        target_id TEXT NOT NULL,
                        confidence REAL NOT NULL,
                        valid_from_ms INTEGER NOT NULL,
                        valid_to_ms INTEGER,
                        provenance TEXT NOT NULL,
                        FOREIGN KEY (source_id) REFERENCES graph_entities(entity_id),
                        FOREIGN KEY (target_id) REFERENCES graph_entities(entity_id)
                    );
                """)
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS temporal_episodes (
                        episode_id TEXT PRIMARY KEY,
                        timestamp_ms INTEGER NOT NULL,
                        topic TEXT NOT NULL,
                        summary TEXT NOT NULL,
                        linked_entity_ids_json TEXT NOT NULL
                    );
                """)
                conn.execute("CREATE INDEX IF NOT EXISTS idx_rel_source ON graph_relations(source_id);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_rel_target ON graph_relations(target_id);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_ep_time ON temporal_episodes(timestamp_ms);")

    def upsert_entity(
        self,
        name: str,
        entity_type: str = "topic",
        attributes: Optional[Dict[str, Any]] = None,
    ) -> GraphEntity:
        name_clean = name.strip()
        now_ms = int(time.time() * 1000)
        entity_id = f"ent_{hash(name_clean.lower()) & 0xFFFFFFFF:08x}"

        with self._lock:
            with self._get_connection() as conn:
                cur = conn.execute("SELECT entity_id, attributes_json FROM graph_entities WHERE name = ?", (name_clean,))
                row = cur.fetchone()
                attrs = attributes or {}
                if row:
                    existing_attrs = json.loads(row[1])
                    existing_attrs.update(attrs)
                    attrs = existing_attrs
                    entity_id = row[0]
                    conn.execute("""
                        UPDATE graph_entities
                        SET entity_type = ?, attributes_json = ?, updated_at_ms = ?
                        WHERE entity_id = ?
                    """, (entity_type, json.dumps(attrs, ensure_ascii=False), now_ms, entity_id))
                else:
                    conn.execute("""
                        INSERT INTO graph_entities (entity_id, name, entity_type, attributes_json, created_at_ms, updated_at_ms)
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, (entity_id, name_clean, entity_type, json.dumps(attrs, ensure_ascii=False), now_ms, now_ms))

        return GraphEntity(
            entity_id=entity_id,
            name=name_clean,
            entity_type=entity_type,
            attributes=attrs,
            updated_at_ms=now_ms,
        )

    def add_relation(
        self,
        source_name: str,
        relation_type: str,
        target_name: str,
        confidence: float = 1.0,
        provenance: str = "conversation",
    ) -> GraphRelation:
        src = self.upsert_entity(source_name)
        tgt = self.upsert_entity(target_name)
        now_ms = int(time.time() * 1000)
        rel_id = f"rel_{hash(f'{src.entity_id}:{relation_type}:{tgt.entity_id}') & 0xFFFFFFFF:08x}"

        rel = GraphRelation(
            relation_id=rel_id,
            source_id=src.entity_id,
            relation_type=relation_type,
            target_id=tgt.entity_id,
            confidence=confidence,
            valid_from_ms=now_ms,
            provenance=provenance,
        )

        with self._lock:
            with self._get_connection() as conn:
                conn.execute("""
                    INSERT OR REPLACE INTO graph_relations (
                        relation_id, source_id, relation_type, target_id, confidence,
                        valid_from_ms, valid_to_ms, provenance
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    rel.relation_id,
                    rel.source_id,
                    rel.relation_type,
                    rel.target_id,
                    rel.confidence,
                    rel.valid_from_ms,
                    rel.valid_to_ms,
                    rel.provenance,
                ))

        logger.info("🕸️ Knowledge Graph: Linked '%s' -[%s]-> '%s'", source_name, relation_type, target_name)
        return rel

    def multi_hop_query(
        self,
        start_entity_name: str,
        max_depth: int = 2,
    ) -> List[Dict[str, Any]]:
        """Finds all multi-hop paths branching from the start entity."""
        start_src = self.upsert_entity(start_entity_name)
        paths: List[Dict[str, Any]] = []

        with self._lock:
            with self._get_connection() as conn:
                conn.row_factory = sqlite3.Row
                # Breadth-first traversal up to max_depth
                queue: List[Tuple[str, str, int, List[str]]] = [
                    (start_src.entity_id, start_src.name, 0, [start_src.name])
                ]
                visited: Set[str] = {start_src.entity_id}

                while queue:
                    curr_id, curr_name, depth, path = queue.pop(0)
                    if depth >= max_depth:
                        continue

                    cur = conn.execute("""
                        SELECT r.relation_type, e.entity_id as target_id, e.name as target_name, e.entity_type
                        FROM graph_relations r
                        JOIN graph_entities e ON r.target_id = e.entity_id
                        WHERE r.source_id = ?
                    """, (curr_id,))

                    for row in cur.fetchall():
                        target_id = row["target_id"]
                        target_name = row["target_name"]
                        rel_type = row["relation_type"]
                        new_path = path + [f"-[{rel_type}]->", target_name]

                        paths.append({
                            "source": curr_name,
                            "relation": rel_type,
                            "target": target_name,
                            "target_type": row["entity_type"],
                            "depth": depth + 1,
                            "path_str": " ".join(new_path),
                        })

                        if target_id not in visited:
                            visited.add(target_id)
                            queue.append((target_id, target_name, depth + 1, new_path))

        return paths

    def record_episode(self, topic: str, summary: str, entity_names: List[str]) -> TemporalEpisode:
        now_ms = int(time.time() * 1000)
        ep_id = f"ep_{now_ms}_{hash(topic) & 0xFFFF:04x}"
        linked_ids = [self.upsert_entity(name).entity_id for name in entity_names]

        ep = TemporalEpisode(
            episode_id=ep_id,
            timestamp_ms=now_ms,
            topic=topic,
            summary=summary,
            linked_entity_ids=linked_ids,
        )

        with self._lock:
            with self._get_connection() as conn:
                conn.execute("""
                    INSERT INTO temporal_episodes (episode_id, timestamp_ms, topic, summary, linked_entity_ids_json)
                    VALUES (?, ?, ?, ?, ?)
                """, (ep.episode_id, ep.timestamp_ms, ep.topic, ep.summary, json.dumps(ep.linked_entity_ids)))

        return ep

    def get_timeline(self, limit: int = 5) -> List[Dict[str, Any]]:
        with self._lock:
            with self._get_connection() as conn:
                conn.row_factory = sqlite3.Row
                cur = conn.execute("""
                    SELECT episode_id, timestamp_ms, topic, summary, linked_entity_ids_json
                    FROM temporal_episodes
                    ORDER BY timestamp_ms DESC
                    LIMIT ?
                """, (limit,))
                return [dict(row) for row in cur.fetchall()]
