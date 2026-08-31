from __future__ import annotations

import asyncio
import base64
import json
from collections import deque
from datetime import UTC, datetime
from typing import Any

import httpx

from .events import EventHub
from .memory_curator import MemoryCurator
from .models import AgentRole

class AmbientObserver:
    """Passively observes the screen and maintains a rolling visual summary."""

    def __init__(self, events: EventHub, curator: MemoryCurator, get_vision_config: Any) -> None:
        self.events = events
        self.curator = curator
        self.get_vision_config = get_vision_config
        self.scene_ring: deque[dict[str, Any]] = deque(maxlen=20)
        self._worker: asyncio.Task[None] | None = None
        self._stopping = False
        self._last_curated_time = datetime.min.replace(tzinfo=UTC)

    async def start(self) -> None:
        if self._worker is not None and not self._worker.done():
            return
        self._stopping = False
        self._worker = asyncio.create_task(self._loop(), name="ren-ambient-observer")

    async def stop(self) -> None:
        self._stopping = True
        if self._worker is not None:
            self._worker.cancel()
            await asyncio.gather(self._worker, return_exceptions=True)
            self._worker = None

    def latest_scene(self) -> dict[str, Any] | None:
        return self.scene_ring[-1] if self.scene_ring else None

    async def _loop(self) -> None:
        while not self._stopping:
            try:
                await self._observe()
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
            await asyncio.sleep(15)

    async def _observe(self) -> None:
        if not self.events.connected_tool_shells:
            return

        vision = self.get_vision_config(AgentRole.PRESENCE)
        if not vision:
            return

        capture = await self.events.request_shell(
            "ren.screen.capture", {"display": "virtual"}, timeout=8
        )
        if not capture.get("ok", True):
            return

        encoded = str(capture.pop("jpeg_base64", ""))
        if not encoded:
            return

        image = base64.b64decode(encoded, validate=True)
        headers = {
            "Device-Id": vision["device_id"],
            "Client-Id": vision["client_id"],
        }
        if vision["token"]:
            headers["Authorization"] = f"Bearer {vision['token']}"
        files = {
            "question": (None, "Briefly describe what is currently happening on the screen."),
            "file": ("screen.jpg", image, "image/jpeg"),
        }
        
        async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
            response = await client.post(vision["url"], headers=headers, files=files)
        response.raise_for_status()

        try:
            analysis = response.json()
        except json.JSONDecodeError:
            analysis = {"text": response.text}

        now = datetime.now(UTC)
        scene = {
            "observed_at": now.isoformat(),
            "analysis": analysis,
            "process": capture.get("process"),
            "window": capture.get("window"),
        }
        self.scene_ring.append(scene)

        if (now - self._last_curated_time).total_seconds() > 300:
            await self.curator.enqueue(
                f"User desktop observation: {json.dumps(analysis, ensure_ascii=False)}",
                event_type="ambient_scene",
                source_role="ambient"
            )
            self._last_curated_time = now
