"""Context MCP Service providing unlimited local environment context."""

from __future__ import annotations

import json
from typing import Any

from src.context.master_context import MasterContextProvider


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


class ContextToolService:
    """Service to supply master environment context and runtime configuration to the AI."""

    def __init__(self, provider: MasterContextProvider | None = None) -> None:
        self.provider = provider or MasterContextProvider.get_instance()

    def get_master_context_payload(
        self, _args: dict[str, Any] | None = None
    ) -> str:
        content = self.provider.get_master_context()
        return _json({"status": "success", "master_context": content})

    def get_full_runtime_context_payload(
        self, _args: dict[str, Any] | None = None
    ) -> str:
        ctx = self.provider.get_complete_runtime_context()
        return _json({"status": "success", "runtime_context": ctx})
