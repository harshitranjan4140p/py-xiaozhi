from __future__ import annotations

import asyncio


def test_wake_word_opens_conversation_until_silence_timeout():
    from src.bootstrap.session import ConversationSession
    from src.constants.constants import DeviceState, ListeningMode

    events = []

    class Protocol:
        def is_audio_channel_opened(self):
            return True

        async def send_start_listening(self, mode):
            events.append(("listen", mode))

        async def send_stop_listening(self):
            events.append(("stop", None))

    class State:
        keep_listening = False
        aec_enabled = True

        def set_listening_mode(self, mode):
            self.listening_mode = mode
            events.append(("mode", mode))

        def set_keep_listening(self, value):
            self.keep_listening = value

        async def set_device_state(self, state):
            self.device_state = state
            events.append(("state", state))

    async def scenario():
        state = State()
        session = ConversationSession(
            state,
            Protocol(),
            plugins=None,  # type: ignore[arg-type]
            conversation_idle_seconds=0.05,
        )
        await session.start_wake_word_conversation()
        assert state.keep_listening is True
        assert ("listen", ListeningMode.REALTIME) in events
        assert ("state", DeviceState.LISTENING) in events

        await asyncio.sleep(0.03)
        session.refresh_conversation_timeout()
        await asyncio.sleep(0.03)
        assert state.keep_listening is True

        # Ren's own reply is not silence: the timeout begins after TTS stops.
        await session._handle_tts_start()
        await asyncio.sleep(0.06)
        assert state.keep_listening is True
        await session._handle_tts_stop()
        await asyncio.sleep(0.06)
        assert state.keep_listening is False
        assert ("stop", None) in events
        assert events[-1] == ("state", DeviceState.IDLE)

    asyncio.run(scenario())


def test_online_music_tools_are_not_advertised():
    from src.mcp.mcp_server import McpServer

    server = McpServer()
    server.add_common_tools(music_player=object())
    names = {tool.name for tool in server.tools}
    assert not any(name.startswith("music_player.") for name in names)
