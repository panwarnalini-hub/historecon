import pytest
from historecon.settings import HistoreconSettings


def test_settings_load_environment_defaults_and_overrides():
    settings = HistoreconSettings.from_env({
        "HISTORECON_POLL_INTERVAL_SECONDS": "5",
        "HISTORECON_MAX_ATTEMPTS": "4",
        "HISTORECON_LOG_LEVEL": "debug",
    })
    assert settings.poll_interval_seconds == 5
    assert settings.max_attempts == 4
    assert settings.log_level == "DEBUG"


@pytest.mark.parametrize("env", [
    {"HISTORECON_POLL_INTERVAL_SECONDS": "0"},
    {"HISTORECON_MAX_ATTEMPTS": "zero"},
    {"HISTORECON_LOG_LEVEL": "VERBOSE"},
    {"HISTORECON_BASE_RETRY_SECONDS": "60", "HISTORECON_MAX_RETRY_SECONDS": "30"},
])
def test_settings_reject_invalid_values(env):
    with pytest.raises(ValueError):
        HistoreconSettings.from_env(env)
