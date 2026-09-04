from pathlib import Path

import pytest

from ren_core.config import Settings, XiaoZhiSettings, _validate_settings


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "[::1]", "localhost"])
def test_config_accepts_loopback_api_hosts(tmp_path: Path, host: str) -> None:
    _validate_settings(Settings(data_dir=tmp_path, host=host))


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.20", "ren.example.com"])
def test_config_rejects_non_loopback_api_hosts(tmp_path: Path, host: str) -> None:
    with pytest.raises(ValueError, match="loopback"):
        _validate_settings(Settings(data_dir=tmp_path, host=host))


@pytest.mark.parametrize("port", [0, 65536])
def test_config_rejects_invalid_api_ports(tmp_path: Path, port: int) -> None:
    with pytest.raises(ValueError, match="api_port"):
        _validate_settings(Settings(data_dir=tmp_path, port=port))


def test_config_rejects_required_wake_gate_without_words(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="wake_words"):
        _validate_settings(
            Settings(
                data_dir=tmp_path,
                xiaozhi=XiaoZhiSettings(wake_word_required=True, wake_words=()),
            )
        )
