"""LightRAG Fast Knowledge Graph RAG Package."""

from .register import register_lightrag_tools
from .service import LightRAGService

__all__ = ["register_lightrag_tools", "LightRAGService"]
