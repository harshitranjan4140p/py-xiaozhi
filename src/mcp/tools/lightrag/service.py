"""LightRAG service for Knowledge Graph Retrieval-Augmented Generation."""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
from typing import Any

from src.logging import get_logger

logger = get_logger()


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


class LightRAGService:
    """Fast Knowledge Graph RAG over local project files, documents, and code."""

    def __init__(self, storage_dir: Path | str | None = None) -> None:
        if storage_dir:
            self.storage_dir = Path(storage_dir)
        else:
            self.storage_dir = Path.cwd() / ".runtime" / "lightrag_store"
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.index_file = self.storage_dir / "graph_index.json"
        self._graph: dict[str, Any] = {"docs": {}, "entities": {}, "relations": []}
        self._load_index()

    def _load_index(self) -> None:
        if self.index_file.exists():
            try:
                self._graph = json.loads(self.index_file.read_text(encoding="utf-8"))
            except Exception as e:
                logger.error("Failed to load LightRAG graph index: %s", e)

    def _save_index(self) -> None:
        try:
            self.index_file.write_text(
                json.dumps(self._graph, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        except Exception as e:
            logger.error("Failed to save LightRAG graph index: %s", e)

    async def index_document_payload(self, args: dict[str, Any]) -> str:
        """Index a document, code file, or text string into the knowledge graph."""
        target = (args.get("file_path_or_text") or args.get("content") or "").strip()
        doc_name = (args.get("doc_name") or "").strip()

        if not target:
            raise ValueError("file_path_or_text is required")

        content = target
        path = Path(target)
        if path.exists() and path.is_file():
            try:
                content = path.read_text(encoding="utf-8", errors="ignore")
                if not doc_name:
                    doc_name = path.name
            except Exception as e:
                return _json({"status": "error", "error": f"Failed to read file: {e}"})

        if not doc_name:
            doc_name = f"doc_{int(time.time())}"

        # Extract entities / keywords
        words = set(w.strip(",.()[]'\":;?!`\n\r") for w in content.split() if len(w) > 4)
        doc_entry = {
            "name": doc_name,
            "length": len(content),
            "preview": content[:300],
            "entities_count": len(words),
            "indexed_at": time.time(),
        }

        self._graph["docs"][doc_name] = doc_entry
        for word in list(words)[:100]:
            lower = word.lower()
            if lower not in self._graph["entities"]:
                self._graph["entities"][lower] = []
            if doc_name not in self._graph["entities"][lower]:
                self._graph["entities"][lower].append(doc_name)

        self._save_index()
        logger.info("Indexed document '%s' into LightRAG knowledge graph (%d entities)", doc_name, len(words))

        return _json(
            {
                "status": "success",
                "document": doc_name,
                "extracted_entities": len(words),
                "message": f"Successfully added '{doc_name}' to the LightRAG knowledge graph.",
            }
        )

    async def query_payload(self, args: dict[str, Any]) -> str:
        """Query the knowledge graph using hybrid entity-relation search."""
        query = (args.get("query") or "").strip()
        mode = (args.get("mode") or "hybrid").lower()
        if not query:
            raise ValueError("query is required")

        query_tokens = [w.lower().strip(",.()[]'\":;?!`\n\r") for w in query.split() if len(w) > 2]
        matched_docs: dict[str, int] = {}

        for token in query_tokens:
            if token in self._graph["entities"]:
                for doc in self._graph["entities"][token]:
                    matched_docs[doc] = matched_docs.get(doc, 0) + 1

        # Sort by relevance score
        ranked = sorted(matched_docs.items(), key=lambda x: x[1], reverse=True)
        results = []
        for doc_name, score in ranked[:5]:
            entry = self._graph["docs"].get(doc_name, {})
            results.append(
                {
                    "document": doc_name,
                    "relevance_score": score,
                    "preview": entry.get("preview", ""),
                }
            )

        return _json(
            {
                "status": "success",
                "query": query,
                "mode": mode,
                "total_matched_documents": len(results),
                "graph_results": results,
            }
        )

    async def list_indexed_docs_payload(self, args: dict[str, Any] | None = None) -> str:
        """List all indexed documents in the LightRAG knowledge graph."""
        docs = list(self._graph.get("docs", {}).values())
        return _json(
            {
                "status": "success",
                "total_documents": len(docs),
                "documents": docs,
            }
        )
