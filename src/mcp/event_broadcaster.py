"""Proactive Conversational Event Broadcaster for Ren AI.

Routes asynchronous background events (timer expirations, deep agent task completions,
autonomous memory alerts) directly into the active voice conversation stream so that
the Front Voice AI (Ren AI) weaves them naturally into speech without robotic artifacts.
"""

from __future__ import annotations

import asyncio
import json
import threading
from typing import Any, Callable

from src.logging import get_logger
from src.logging.session_tracer import SessionTracer

logger = get_logger()


class EventBroadcaster:
    """Singleton dispatcher for conversational background notifications and context weaving."""

    _instance: EventBroadcaster | None = None
    _lock = threading.RLock()

    def __init__(self) -> None:
        self._send_callback: Callable[[str], Any] | None = None

    @classmethod
    def get_instance(cls) -> EventBroadcaster:
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def register_send_callback(self, callback: Callable[[str], Any]) -> None:
        """Register the conversation protocol send hook."""
        self._send_callback = callback
        logger.info("Registered proactive conversational event hook")

    def broadcast(self, message: str, event_type: str = "SYSTEM_EVENT") -> None:
        """Broadcast a natural conversational cue to the Level 1 Voice AI."""
        logger.info("Broadcasting proactive event [%s]: %s", event_type, message)
        SessionTracer.get_instance()._append(
            event_type,
            {"message": message},
            f"Proactive Event: {message}",
        )

        if not self._send_callback:
            logger.debug("No active voice send callback registered; event logged only")
            return

        payload = {
            "type": "listen",
            "state": "detect",
            "text": (
                f"[SYSTEM_UPDATE: {message}. "
                "Instructions: Weave this update smoothly into your conversation with the user in your natural voice. "
                "Do NOT read out brackets or system labels.]"
            ),
            "mode": "auto",
        }

        try:
            res = self._send_callback(json.dumps(payload, ensure_ascii=False))
            if asyncio.iscoroutine(res):
                try:
                    loop = asyncio.get_running_loop()
                    loop.create_task(res)
                except RuntimeError:
                    asyncio.run(res)
        except Exception as e:
            logger.warning("Failed to broadcast proactive event: %s", e)
