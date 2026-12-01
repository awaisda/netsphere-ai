"""P0-4: refuse to start outside development with public default secrets."""
import pytest
from pydantic import ValidationError

from app.core.config import DEFAULT_ENCRYPTION_KEY, DEFAULT_JWT_SECRET, Settings

STRONG = "x" * 48


@pytest.mark.parametrize("env", ["production", "staging"])
def test_default_jwt_secret_is_rejected(env):
    with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
        Settings(APP_ENV=env, JWT_SECRET_KEY=DEFAULT_JWT_SECRET, ENCRYPTION_KEY=STRONG, JWT_PRIVATE_KEY_PATH="missing.pem")


def test_short_jwt_secret_and_default_encryption_key_are_rejected():
    with pytest.raises(ValidationError) as error:
        Settings(APP_ENV="production", JWT_SECRET_KEY="short", ENCRYPTION_KEY=DEFAULT_ENCRYPTION_KEY, JWT_PRIVATE_KEY_PATH="missing.pem")
    assert "JWT_SECRET_KEY" in str(error.value) and "ENCRYPTION_KEY" in str(error.value)


def test_production_with_strong_secrets_starts():
    settings = Settings(APP_ENV="production", JWT_SECRET_KEY=STRONG, ENCRYPTION_KEY=STRONG, JWT_PRIVATE_KEY_PATH="missing.pem")
    assert settings.is_production and not settings.is_development


def test_development_keeps_working_with_defaults():
    assert Settings(APP_ENV="development", JWT_SECRET_KEY=DEFAULT_JWT_SECRET).is_development
