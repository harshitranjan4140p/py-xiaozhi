"""界面上的按键、发文本、模式切换等，转成协议调用."""

from typing import TYPE_CHECKING

from src.constants.constants import AbortReason, DeviceState, ListeningMode
from src.core.event_bus import Events
from src.logging import get_logger

if TYPE_CHECKING:
    from src.bootstrap.protocols import PluginCommands, PluginContext
    from src.plugins.ui_presenter import UiPresenter

logger = get_logger()


class SessionActions:
    """会话相关操作."""

    def __init__(
        self,
        ctx: "PluginContext",
        cmd: "PluginCommands",
        presenter: "UiPresenter",
    ) -> None:
        self._ctx = ctx
        self._cmd = cmd
        self._ui = presenter
        self._manual_recording = False
        # Ren now has one interaction model: a hands-free conversation that
        # returns to local wake-only mode after the configured idle timeout.
        self._auto_mode = True
        self._auto_session_active = False

    @property
    def auto_mode(self) -> bool:
        return self._auto_mode

    @property
    def auto_session_active(self) -> bool:
        return self._auto_session_active

    @property
    def manual_recording(self) -> bool:
        return self._manual_recording

    def subscribe(self, bus) -> None:
        bus.on(Events.UI_BUTTON_PRESS, self.press)
        bus.on(Events.UI_BUTTON_RELEASE, self.release)
        bus.on(Events.UI_MANUAL_TOGGLE, self.manual_toggle)
        bus.on(Events.UI_AUTO_TOGGLE, self.auto_toggle)
        bus.on(Events.UI_AUTO_START, self.auto_session_toggle)
        bus.on(Events.UI_ABORT_REQUEST, self.abort)
        bus.on(Events.UI_SEND_TEXT, self.send_text_from_event)
        bus.on(Events.UI_QUIT_REQUEST, self.request_shutdown)
        logger.info("SessionActions 已订阅 UI 用户操作事件")

    def on_device_state_changed(self, state) -> None:
        if state == DeviceState.IDLE and self._auto_session_active:
            self._auto_session_active = False
            self._ui.set_button_text("Start conversation")
        elif state in (DeviceState.LISTENING, DeviceState.SPEAKING):
            if not self._auto_session_active:
                self._auto_session_active = True
            self._ui.set_button_text("End conversation")

    async def request_shutdown(self, _data=None) -> None:
        self._cmd.request_shutdown()

    def _listen_mode(self) -> ListeningMode:
        aec = self._ctx.get_config().get_config("AEC_OPTIONS.ENABLED", True)
        return ListeningMode.REALTIME if aec else ListeningMode.AUTO_STOP

    async def _publish_conversation_request(self, source: str) -> None:
        """Publish a local conversation request for optional integrations."""
        event_bus = getattr(self._ctx, "event_bus", None)
        if event_bus is None:
            return
        await event_bus.emit(
            Events.USER_CONVERSATION_REQUEST,
            source,
        )

    async def _ensure_listen_session(self) -> bool:
        # 空闲时直接 detect，服务端常会丢；先听再发
        if self._ctx.is_listening() or self._ctx.is_speaking():
            return True
        await self._publish_conversation_request("ui")
        if not await self._cmd.connect_protocol():
            logger.warning("无法建立协议连接，取消会话操作")
            return False
        await self._cmd.start_wake_word_conversation()
        self._auto_session_active = True
        self._ui.set_button_text("End conversation")
        logger.debug(f"已开启免手持对话: mode={self._listen_mode()}")
        return True

    async def send_text_from_event(self, data) -> None:
        if hasattr(data, "text"):
            text = data.text
        elif isinstance(data, dict):
            text = data.get("text", "")
        elif isinstance(data, str):
            text = data
        else:
            logger.warning(f"无效的发送文本数据: {type(data)}")
            return
        await self.send_text(text)

    async def send_text(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return

        logger.info(f"发送文本: {text[:40]}{'...' if len(text) > 40 else ''}")

        if self._ctx.is_speaking():
            await self._cmd.abort_speaking(AbortReason.USER_INTERRUPTION)

        if not await self._ensure_listen_session():
            return

        await self._cmd.send_wake_word_detected(text)

    async def press(self, _data=None) -> None:
        # Backwards-compatible event: old UI/shortcut press now toggles the
        # same hands-free session instead of beginning hold-to-talk recording.
        await self.auto_session_toggle()

    async def release(self, _data=None) -> None:
        return None

    async def manual_toggle(self, _data=None) -> None:
        await self.auto_session_toggle()

    async def auto_toggle(self, _data=None) -> None:
        await self.auto_session_toggle()

    async def auto_session_toggle(self, _data=None) -> None:
        # 主按钮：开始对话 / 停止对话
        if (
            self._auto_session_active
            or self._ctx.is_listening()
            or self._ctx.is_speaking()
        ):
            await self._stop_auto_session()
            return

        if not await self._ensure_listen_session():
            return
        logger.debug("自动模式：开始对话")

    async def _stop_auto_session(self) -> None:
        # 先 stop 清 keep_listening，再 abort，免得打断后又被续听拉回去
        try:
            if self._ctx.is_speaking():
                await self._cmd.stop_listening()
                await self._cmd.abort_speaking(AbortReason.USER_INTERRUPTION)
            else:
                await self._cmd.stop_listening()
        finally:
            self._auto_session_active = False
            self._ui.set_button_text("Start conversation")
            logger.debug("免手持模式：停止对话")

    async def abort(self, _data=None) -> None:
        await self._cmd.abort_speaking(AbortReason.USER_INTERRUPTION)
