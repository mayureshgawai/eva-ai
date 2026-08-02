from config.settings import LLMProvider, Settings
from permissions.enums import PermissionLevel


def test_settings_defaults_ignore_local_env_file() -> None:
    test_settings = Settings(_env_file=None)

    assert test_settings.app_name == "Eva"
    assert test_settings.llm_provider == LLMProvider.ANTHROPIC
    assert test_settings.default_permission_level == PermissionLevel.ASK_BEFORE_WRITE
    assert test_settings.database_url.startswith("sqlite+aiosqlite://")


def test_settings_read_from_environment(monkeypatch) -> None:
    monkeypatch.setenv("APP_NAME", "TestBot")
    monkeypatch.setenv("LLM_PROVIDER", "ollama")

    test_settings = Settings(_env_file=None)

    assert test_settings.app_name == "TestBot"
    assert test_settings.llm_provider == LLMProvider.OLLAMA
