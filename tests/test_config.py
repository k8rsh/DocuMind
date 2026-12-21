import pytest
from pydantic import ValidationError

from documind.config import Settings


def test_log_level_is_normalized_case_insensitively():
    assert Settings(_env_file=None, log_level="debug").log_level == "DEBUG"


def test_invalid_log_level_fails_configuration_validation():
    with pytest.raises(ValidationError, match="LOG_LEVEL must be"):
        Settings(_env_file=None, log_level="trace")
