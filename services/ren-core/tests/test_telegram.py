import json
from pathlib import Path

import httpx
import pytest

from ren_core.config import TelegramSettings, load_settings
from ren_core.database import Database
from ren_core.events import EventHub
from ren_core.telegram import TelegramService


def test_telegram_settings_load_without_secret_material(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text(
        "[telegram]\n"
        "enabled = true\n"
        "poll_timeout_seconds = 11\n"
        "forward_messages_to_presence = false\n",
        encoding="utf-8",
    )
    settings = load_settings(config)
    assert settings.telegram.enabled is True
    assert settings.telegram.poll_timeout_seconds == 11
    assert settings.telegram.forward_messages_to_presence is False
    assert settings.telegram.token_file == ""


@pytest.mark.asyncio
async def test_telegram_pairs_only_with_local_code_and_sends_without_leaking_token(
    tmp_path: Path,
) -> None:
    requests: list[dict] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True, "result": {}})

    database = Database(tmp_path / "ren.db")
    await database.initialize()
    token = "123456789:abcdefghijklmnopqrstuvwxyz_ABCD"
    token_path = tmp_path / "secrets" / "telegram_bot_token.txt"
    token_path.parent.mkdir(parents=True)
    token_path.write_text(token, encoding="utf-8")
    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    service = TelegramService(
        database,
        EventHub(),
        TelegramSettings(),
        tmp_path,
        client=client,
    )
    try:
        code = service._ensure_pairing_code()
        await service._handle_update(
            token,
            {
                "update_id": 1,
                "message": {
                    "chat": {"id": 4242},
                    "from": {"id": 7},
                    "text": f"/start {code}",
                },
            },
        )
        assert service._read_chat_id() == 4242
        assert await service.send_message("Timer finished") is True
        status = await service.status()
        assert status["configured"] is True
        assert status["paired"] is True
        assert token not in json.dumps(status)
        assert requests[-1] == {"chat_id": 4242, "text": "Timer finished"}
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_telegram_ignores_unpaired_and_foreign_chats(tmp_path: Path) -> None:
    requests: list[dict] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True, "result": {}})

    database = Database(tmp_path / "ren.db")
    await database.initialize()
    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    service = TelegramService(
        database,
        EventHub(),
        TelegramSettings(),
        tmp_path,
        client=client,
    )
    try:
        code = service._ensure_pairing_code()
        await service._handle_update(
            "token",
            {"message": {"chat": {"id": 10}, "text": f"/start wrong-{code}"}},
        )
        assert service._read_chat_id() is None
        service._write_private(service.chat_id_path, "20")
        await service._handle_update(
            "token",
            {"message": {"chat": {"id": 21}, "text": "/status"}},
        )
        assert requests == []
    finally:
        await client.aclose()
