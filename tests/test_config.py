import pytest
from pydantic import ValidationError

from documind.config import Settings


def test_log_level_is_normalized_case_insensitively():
    assert Settings(_env_file=None, log_level="debug").log_level == "DEBUG"


def test_invalid_log_level_fails_configuration_validation():
    with pytest.raises(ValidationError, match="LOG_LEVEL must be"):
        Settings(_env_file=None, log_level="trace")


def test_ollama_defaults_are_local_and_bounded():
    config = Settings(_env_file=None)
    assert config.ollama_base_url == "http://127.0.0.1:11434"
    assert config.ollama_model == "qwen2.5:3b"
    assert config.ollama_max_retries <= 3
    assert config.ollama_timeout_seconds <= 600


@pytest.mark.parametrize("url", ["file:///tmp/ollama", "http://user:pass@host:11434", "http://host:11434/api"])
def test_ollama_base_url_rejects_unsafe_or_non_base_urls(url):
    with pytest.raises(ValidationError, match="OLLAMA_BASE_URL"):
        Settings(_env_file=None, ollama_base_url=url)


def test_ollama_base_url_accepts_http_host_and_trailing_slash():
    config = Settings(_env_file=None, ollama_base_url="http://ollama.local:11434/")
    assert config.ollama_base_url == "http://ollama.local:11434"
