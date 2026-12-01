"""Test configuration.

Environment is set *before* `app` is imported, because settings are read at
import time. Integration tests need PostgreSQL: they use TEST_DATABASE_URL
(default: a `netsphere_test` database on localhost) and are skipped when it is
unreachable. Unit tests need nothing.
"""
import os

os.environ.setdefault(
    "TEST_DATABASE_URL", "postgresql+asyncpg://netsphere:netsphere@localhost:5432/netsphere_test"
)
os.environ.update(
    {
        "DATABASE_URL": os.environ["TEST_DATABASE_URL"],
        "APP_ENV": "development",
        "DEBUG": "false",
        "RATE_LIMIT_ENABLED": "false",
        "SEED_DEFAULT_ALERT_RULES": "false",  # tests create their own rules
        "ALLOW_SELF_REGISTRATION": "true",  # fixtures register users; the default (off) is tested explicitly
        "BCRYPT_ROUNDS": "4",  # fast hashing in tests
        "JWT_ALGORITHM": "HS256",
        "JWT_SECRET_KEY": "test-secret-key-that-is-long-enough-for-hs256-signing",
        "JWT_PRIVATE_KEY_PATH": "./does-not-exist.pem",
        "JWT_PUBLIC_KEY_PATH": "./does-not-exist.pem",
        "AI_API_KEY": "",  # assistant runs in local (no-LLM) mode
        "FIRST_SUPERUSER_EMAIL": "admin@example.com",
        "FIRST_SUPERUSER_USERNAME": "admin",
        "FIRST_SUPERUSER_PASSWORD": "Admin-Test-Pass-123!",
        "CELERY_BROKER_URL": "redis://127.0.0.1:1/1",  # unreachable -> inline execution
    }
)
