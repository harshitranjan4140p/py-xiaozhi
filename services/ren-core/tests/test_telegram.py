import asyncio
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
    assert settings.telegram.notify_timers is True
    assert settings.telegram.notify_requested_jobs is True
    assert settings.telegram.notify_important_research is True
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
        assert await service.send_message("Timer finished", kind="timer") is True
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


@pytest.mark.asyncio
async def test_telegram_turn_is_durable_correlated_and_completed(tmp_path: Path) -> None:
    requests: list[tuple[str, bytes]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append((request.url.path, request.content))
        return httpx.Response(200, json={"ok": True, "result": {}})

    database = Database(tmp_path / "ren.db")
    await database.initialize()
    token_path = tmp_path / "secrets" / "telegram_bot_token.txt"
    token_path.parent.mkdir(parents=True)
    token_path.write_text("token", encoding="utf-8")
    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    service = TelegramService(
        database, EventHub(), TelegramSettings(), tmp_path, client=client
    )
    service._write_private(service.chat_id_path, "42")
    exchanges: list[tuple[str, str]] = []

    async def inbound(request_id: str, text: str, attempt: int) -> bool:
        assert attempt == 1
        assert text == "Are you there?"
        return await service.reply_to_turn(request_id, "Yep, I'm here.")

    async def exchange(user_text: str, reply_text: str) -> None:
        exchanges.append((user_text, reply_text))

    service.set_inbound_handler(inbound)
    service.set_exchange_handler(exchange)
    await service._handle_update(
        "token",
        {
            "update_id": 10,
            "message": {
                "message_id": 7,
                "chat": {"id": 42},
                "from": {"id": 42},
                "text": "Are you there?",
            },
        },
    )
    worker = asyncio.create_task(service._turn_loop())
    try:
        for _ in range(50):
            row = await database.fetch_one("SELECT * FROM telegram_turns")
            if row and row["state"] == "completed":
                break
            await asyncio.sleep(0.01)
        assert row is not None
        assert row["state"] == "completed"
        assert row["attempts"] == 1
        assert row["reply_text"] == "Yep, I'm here."
        assert exchanges == [("Are you there?", "Yep, I'm here.")]
        assert any(path.endswith("/sendChatAction") for path, _ in requests)
        assert any(path.endswith("/sendMessage") for path, _ in requests)
    finally:
        service._stopping = True
        service._turn_wake.set()
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        await client.aclose()


@pytest.mark.asyncio
async def test_telegram_voice_uploads_mp3_and_falls_back_to_text(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True, "result": {}})

    database = Database(tmp_path / "ren.db")
    await database.initialize()
    token_path = tmp_path / "secrets" / "telegram_bot_token.txt"
    token_path.parent.mkdir(parents=True)
    token_path.write_text("token", encoding="utf-8")
    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    service = TelegramService(
        database, EventHub(), TelegramSettings(), tmp_path, client=client
    )
    service._write_private(service.chat_id_path, "42")

    async def render(_: str) -> tuple[bytes, str]:
        return b"fake-mp3", "ren.mp3"

    service.set_voice_renderer(render)
    try:
        assert await service.send_voice_message(
            "A short voice reply", kind="user_requested"
        ) is True
        request = requests[-1]
        assert request.url.path.endswith("/sendVoice")
        assert "multipart/form-data" in request.headers["content-type"]
        assert b"fake-mp3" in request.content
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_telegram_suppresses_nonimportant_runtime_chatter(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True, "result": {}})

    database = Database(tmp_path / "ren.db")
    await database.initialize()
    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    service = TelegramService(
        database, EventHub(), TelegramSettings(), tmp_path, client=client
    )
    service._write_private(service.token_path, "token")
    service._write_private(service.chat_id_path, "42")
    try:
        assert await service.send_message(
            "Please wait, I am connecting again.", kind="connection_status"
        ) is False
        assert requests == []
        audit = await database.fetch_one(
            "SELECT action FROM audit_log ORDER BY id DESC LIMIT 1"
        )
        assert audit is not None
        assert audit["action"] == "telegram.message_suppressed"
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_telegram_retries_a_queued_recovery_notice_without_redispatch(
    tmp_path: Path,
) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"ok": True, "result": {}})
        )
    )
    service = TelegramService(
        database, EventHub(), TelegramSettings(), tmp_path, client=client
    )
    service._write_private(service.token_path, "token")
    service._write_private(service.chat_id_path, "42")
    await database.execute(
        "INSERT INTO telegram_turns("
        "id,chat_id,message_id,user_text,reply_text,state,created_at,updated_at"
        ") VALUES (?,?,?,?,?,'delivery_pending',?,?)",
        ("queued-recovery", "42", 9, "hello", "Please retry.", "now", "now"),
    )
    inbound_calls = 0

    async def inbound(_: str, __: str, ___: int) -> bool:
        nonlocal inbound_calls
        inbound_calls += 1
        return False

    service.set_inbound_handler(inbound)
    worker = asyncio.create_task(service._turn_loop())
    try:
        for _ in range(50):
            row = await database.fetch_one(
                "SELECT state FROM telegram_turns WHERE id='queued-recovery'"
            )
            if row and row["state"] == "failed":
                break
            await asyncio.sleep(0.01)
        assert row is not None and row["state"] == "failed"
        assert inbound_calls == 0
    finally:
        service._stopping = True
        service._turn_wake.set()
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        await client.aclose()
