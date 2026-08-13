from src.constants.constants import DeviceState
from src.plugins.ui_presenter import UiPresenter
from src.ui.gui.models.main_model import MainModel
from src.ui.gui.services.emotion_service import EmotionService


def test_main_model_defaults_to_conversational_mode():
    model = MainModel()

    assert model.autoMode is True
    assert model.modeText == "Conversational"
    assert model.buttonText == "Start conversation"


def test_emotion_aliases_resolve_to_generated_ren_avatar():
    service = EmotionService()

    assert service.get_emotion_url("happy").endswith("/ren_avatar/happy.png")
    assert service.get_emotion_url("shocked").endswith("/ren_avatar/alert.png")
    assert service.get_emotion_url("sad").endswith("/ren_avatar/concerned.png")


def test_presenter_uses_live_listening_and_speaking_states():
    class _Viewport:
        def __init__(self):
            self.emotions = []
            self.statuses = []

        def set_emotion(self, emotion):
            self.emotions.append(emotion)

        def set_status(self, status, connected=True):
            self.statuses.append((status, connected))

    viewport = _Viewport()
    presenter = UiPresenter(viewport)
    presenter.show_device_state(DeviceState.LISTENING)
    presenter.show_device_state(DeviceState.SPEAKING)

    assert viewport.emotions == ["listening", "speaking"]
    assert viewport.statuses[-1] == ("Speaking...", True)
