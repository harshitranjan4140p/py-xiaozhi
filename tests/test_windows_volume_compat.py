"""Windows volume compatibility tests."""

from src.mcp.tools.volume import windows


def test_windows_volume_backend_supports_modern_pycaw(monkeypatch):
    """pycaw 2025+ exposes EndpointVolume instead of IMMDevice.Activate."""

    class _Endpoint:
        def GetMasterVolumeLevelScalar(self):
            return 0.42

        def SetMasterVolumeLevelScalar(self, value, _event_context):
            self.value = value

    endpoint = _Endpoint()

    class _Device:
        EndpointVolume = endpoint

    class _AudioUtilities:
        @staticmethod
        def GetSpeakers():
            return _Device()

    original = windows.WindowsVolumeBackend._lazy_import

    def fake_import(self, module_name, attr=None):
        if module_name == "pycaw.pycaw" and attr == "AudioUtilities":
            return _AudioUtilities
        return original(self, module_name, attr)

    monkeypatch.setattr(windows.WindowsVolumeBackend, "_lazy_import", fake_import)

    backend = windows.WindowsVolumeBackend()
    assert backend.get_volume() == 42
    backend.set_volume(65)
    assert endpoint.value == 0.65
