"""主窗口 ViewModel with Live Sub-Agent Activity Tracking."""

from PySide6.QtCore import Property, Signal

from src.ui.gui.models.base_model import BaseModel


class MainModel(BaseModel):
    """主窗口数据模型."""

    # 信号
    ttsTextChanged = Signal()
    musicLineChanged = Signal()
    emotionUrlChanged = Signal()
    statusTextChanged = Signal()
    connectedChanged = Signal()
    autoModeChanged = Signal()
    modeTextChanged = Signal()
    buttonTextChanged = Signal()

    # Sub-agent live signals
    subagentActiveChanged = Signal()
    subagentTaskChanged = Signal()
    subagentStepChanged = Signal()
    subagentResultChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tts_text = ""
        self._music_line = ""
        self._emotion_url = ""
        self._status_text = ""
        self._connected = False
        self._auto_mode = True
        self._mode_text = "Conversational"
        self._button_text = "Start conversation"

        # Sub-agent state
        self._subagent_active = False
        self._subagent_task = ""
        self._subagent_step = ""
        self._subagent_result = ""

    # ========== Properties ==========

    @Property(str, notify=ttsTextChanged)
    def ttsText(self) -> str:
        return self._tts_text

    @Property(str, notify=musicLineChanged)
    def musicLine(self) -> str:
        return self._music_line

    @Property(str, notify=emotionUrlChanged)
    def emotionUrl(self) -> str:
        return self._emotion_url

    @Property(str, notify=statusTextChanged)
    def statusText(self) -> str:
        return self._status_text

    @Property(bool, notify=connectedChanged)
    def connected(self) -> bool:
        return self._connected

    @Property(bool, notify=autoModeChanged)
    def autoMode(self) -> bool:
        return self._auto_mode

    @Property(str, notify=modeTextChanged)
    def modeText(self) -> str:
        return self._mode_text

    @Property(str, notify=buttonTextChanged)
    def buttonText(self) -> str:
        return self._button_text

    @Property(bool, notify=subagentActiveChanged)
    def subagentActive(self) -> bool:
        return self._subagent_active

    @Property(str, notify=subagentTaskChanged)
    def subagentTask(self) -> str:
        return self._subagent_task

    @Property(str, notify=subagentStepChanged)
    def subagentStep(self) -> str:
        return self._subagent_step

    @Property(str, notify=subagentResultChanged)
    def subagentResult(self) -> str:
        return self._subagent_result

    # ========== Setters ==========

    def set_chat_text(self, text: str):
        if self._tts_text != text:
            self._tts_text = text
            self.ttsTextChanged.emit()

    def set_music_line(self, text: str):
        if self._music_line != text:
            self._music_line = text
            self.musicLineChanged.emit()

    def set_emotion_url(self, url: str):
        if self._emotion_url != url:
            self._emotion_url = url
            self.emotionUrlChanged.emit()

    def set_status(self, status: str, connected: bool):
        status_changed = self._status_text != status
        connected_changed = self._connected != connected

        if status_changed:
            self._status_text = status
            self.statusTextChanged.emit()

        if connected_changed:
            self._connected = connected
            self.connectedChanged.emit()

    def set_subagent_activity(self, state: str, task: str, step: str, result: str = ""):
        active = (state == "WORKING")
        if self._subagent_active != active:
            self._subagent_active = active
            self.subagentActiveChanged.emit()

        if self._subagent_task != task:
            self._subagent_task = task
            self.subagentTaskChanged.emit()

        if self._subagent_step != step:
            self._subagent_step = step
            self.subagentStepChanged.emit()

        if result and self._subagent_result != result:
            self._subagent_result = result
            self.subagentResultChanged.emit()

    def set_auto_mode(self, auto: bool):
        if not self._auto_mode:
            self._auto_mode = True
            self._mode_text = "Conversational"
            self._button_text = "Start conversation"
            self.autoModeChanged.emit()
            self.modeTextChanged.emit()
            self.buttonTextChanged.emit()

    def set_button_text(self, text: str):
        if self._button_text != text:
            self._button_text = text
            self.buttonTextChanged.emit()
