from functools import lru_cache
from pathlib import Path
from typing import List, Optional
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# Public placeholder values from the docs/.env.example; never acceptable outside development.
DEFAULT_JWT_SECRET = "your-super-secret-jwt-key-change-in-production-min-32-chars"
DEFAULT_ENCRYPTION_KEY = "your-32-byte-encryption-key-here!!"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # Application
    APP_NAME: str = "NetSphere AI"
    APP_VERSION: str = "1.0.0"
    APP_ENV: str = "development"
    DEBUG: bool = True
    LOG_LEVEL: str = "INFO"

    # Server
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    WORKERS: int = 4

    # Database
    DATABASE_URL: str = Field(
        default="postgresql+asyncpg://netsphere:netsphere@localhost:5432/netsphere",
        validation_alias="DATABASE_URL"
    )
    DATABASE_POOL_SIZE: int = 20
    DATABASE_MAX_OVERFLOW: int = 10
    DATABASE_POOL_TIMEOUT: int = 30
    DATABASE_POOL_RECYCLE: int = 3600

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"
    REDIS_MAX_CONNECTIONS: int = 50

    # Bootstrap admin: created at startup if set and no superuser exists yet.
    FIRST_SUPERUSER_EMAIL: str = ""
    FIRST_SUPERUSER_USERNAME: str = "admin"
    FIRST_SUPERUSER_PASSWORD: str = ""

    # JWT Authentication
    JWT_SECRET_KEY: str = Field(
        default=DEFAULT_JWT_SECRET,
        validation_alias="JWT_SECRET_KEY"
    )
    JWT_ALGORITHM: str = "RS256"
    JWT_PRIVATE_KEY_PATH: str = "./keys/jwt_private.pem"
    JWT_PUBLIC_KEY_PATH: str = "./keys/jwt_public.pem"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    JWT_REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # MFA
    MFA_ISSUER: str = "NetSphere AI"

    # CORS
    CORS_ORIGINS: List[str] = Field(
        default=["http://localhost:3000", "http://localhost:3001"]
    )
    CORS_ALLOW_CREDENTIALS: bool = True
    CORS_ALLOW_METHODS: List[str] = Field(default=["*"])
    CORS_ALLOW_HEADERS: List[str] = Field(default=["*"])

    # Rate Limiting
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_REQUESTS: int = 100
    RATE_LIMIT_WINDOW_SECONDS: int = 60

    # Security
    BCRYPT_ROUNDS: int = 12
    PASSWORD_MIN_LENGTH: int = 12
    PASSWORD_REQUIRE_UPPERCASE: bool = True
    PASSWORD_REQUIRE_LOWERCASE: bool = True
    PASSWORD_REQUIRE_NUMBERS: bool = True
    PASSWORD_REQUIRE_SPECIAL: bool = True

    # Encryption
    ENCRYPTION_KEY: str = DEFAULT_ENCRYPTION_KEY

    # Monitoring
    PROMETHEUS_METRICS_ENABLED: bool = True
    PROMETHEUS_METRICS_PORT: int = 9090
    PROMETHEUS_URL: str = "http://localhost:9090"
    PROMETHEUS_TIMEOUT_SECONDS: int = 10

    # Real-time
    WS_HEARTBEAT_SECONDS: int = 30

    # AI Assistant
    AI_PROVIDER: str = "openai"
    AI_MODEL: str = "gpt-4-turbo-preview"
    AI_API_KEY: str = ""
    AI_MAX_TOKENS: int = 4096
    AI_TEMPERATURE: float = 0.1
    AI_SYSTEM_PROMPT_FILE: str = "./prompts/system_prompt.txt"
    AI_TOOL_MAX_ITERATIONS: int = 6
    MCP_ENABLED: bool = True
    SEED_DEFAULT_ALERT_RULES: bool = True  # sensible starter rules on a fresh install (only when no rule exists)
    METRICS_RAW_RETENTION_DAYS: int = 7  # raw samples; hourly rollups are kept 400 days
    POLL_CHUNK_SIZE: int = 200  # devices per polling task, so workers share the load
    WEBHOOK_ALLOW_PRIVATE: bool = False  # allow notification targets on private networks (internal Mattermost etc.)
    OIDC_ENABLED: bool = False
    OIDC_ISSUER: str = ""  # e.g. https://login.example.com/realms/msp
    OIDC_CLIENT_ID: str = ""
    OIDC_CLIENT_SECRET: str = ""
    OIDC_REDIRECT_URI: str = "http://localhost:8000/api/v1/auth/sso/callback"
    OIDC_FRONTEND_URL: str = "http://localhost:3000"  # where the browser lands after sign-in
    OIDC_AUTO_PROVISION: bool = False  # create a viewer account for unknown verified e-mails
    ALLOW_SELF_REGISTRATION: bool = False  # accounts are normally created by an admin
    MAX_FAILED_LOGINS: int = 5
    LOCKOUT_MINUTES: int = 15
    SYSLOG_ENABLED: bool = False  # UDP receiver; point devices at SYSLOG_PORT
    SYSLOG_HOST: str = "0.0.0.0"
    SYSLOG_PORT: int = 5514  # >1024 so no root is needed; map 514 -> 5514 in Docker
    SYSLOG_RETENTION_DAYS: int = 30

    # Cloud Providers
    AWS_ACCESS_KEY_ID: str = ""
    AWS_SECRET_ACCESS_KEY: str = ""
    AWS_DEFAULT_REGION: str = "us-east-1"
    AZURE_SUBSCRIPTION_ID: str = ""
    AZURE_TENANT_ID: str = ""
    AZURE_CLIENT_ID: str = ""
    AZURE_CLIENT_SECRET: str = ""
    GCP_PROJECT_ID: str = ""
    GOOGLE_APPLICATION_CREDENTIALS: str = ""

    # Simulation
    SIMULATION_DOCKER_NETWORK: str = "netsphere-sim"
    SIMULATION_DEFAULT_ENGINE: str = "docker"
    SIMULATION_ENABLED: bool = True

    # Email
    SMTP_HOST: str = "localhost"
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = "noreply@netsphere.ai"
    SMTP_TLS: bool = True

    # Slack
    SLACK_WEBHOOK_URL: str = ""

    # Vault
    VAULT_ADDR: str = "http://localhost:8200"
    VAULT_TOKEN: str = ""

    # Celery
    CELERY_BROKER_URL: str = "redis://localhost:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/2"
    CELERY_TASK_SERIALIZER: str = "json"
    CELERY_RESULT_SERIALIZER: str = "json"
    CELERY_ACCEPT_CONTENT: List[str] = Field(default=["json"])
    CELERY_TIMEZONE: str = "UTC"
    CELERY_ENABLE_UTC: bool = True

    # File Upload
    MAX_UPLOAD_SIZE_MB: int = 10
    UPLOAD_DIR: str = "./uploads"

    # Backup
    BACKUP_ENABLED: bool = False
    BACKUP_SCHEDULE: str = "0 2 * * *"
    BACKUP_RETENTION_DAYS: int = 30
    BACKUP_S3_BUCKET: str = ""
    BACKUP_S3_PREFIX: str = "netsphere-backups/"

    @field_validator("APP_ENV")
    @classmethod
    def validate_app_env(cls, v: str) -> str:
        allowed = ["development", "staging", "production"]
        if v not in allowed:
            raise ValueError(f"APP_ENV must be one of {allowed}")
        return v

    @field_validator("JWT_ALGORITHM")
    @classmethod
    def validate_jwt_algorithm(cls, v: str) -> str:
        allowed = ["HS256", "RS256", "RS512", "ES256"]
        if v not in allowed:
            raise ValueError(f"JWT_ALGORITHM must be one of {allowed}")
        return v

    @field_validator("AI_PROVIDER")
    @classmethod
    def validate_ai_provider(cls, v: str) -> str:
        allowed = ["openai", "anthropic", "local"]
        if v not in allowed:
            raise ValueError(f"AI_PROVIDER must be one of {allowed}")
        return v

    @field_validator("SIMULATION_DEFAULT_ENGINE")
    @classmethod
    def validate_simulation_engine(cls, v: str) -> str:
        allowed = ["docker", "mininet"]
        if v not in allowed:
            raise ValueError(f"SIMULATION_DEFAULT_ENGINE must be one of {allowed}")
        return v

    @model_validator(mode="after")
    def _refuse_insecure_secrets(self) -> "Settings":
        """Fail fast in staging/production: a public default secret means anyone can
        forge login tokens."""
        if self.APP_ENV == "development":
            return self
        problems = []
        uses_hmac = not Path(self.JWT_PRIVATE_KEY_PATH).exists()
        if uses_hmac and (self.JWT_SECRET_KEY == DEFAULT_JWT_SECRET or len(self.JWT_SECRET_KEY) < 32):
            problems.append("JWT_SECRET_KEY must be set to a random value of at least 32 characters")
        if self.ENCRYPTION_KEY == DEFAULT_ENCRYPTION_KEY:
            problems.append("ENCRYPTION_KEY must be changed from the default")
        if problems:
            raise ValueError(f"Insecure configuration for APP_ENV={self.APP_ENV}: " + "; ".join(problems))
        return self

    @property
    def is_development(self) -> bool:
        return self.APP_ENV == "development"

    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"

    @property
    def database_url_sync(self) -> str:
        """Get synchronous database URL for Alembic migrations."""
        return self.DATABASE_URL.replace("+asyncpg", "+psycopg2")

    def get_jwt_private_key(self) -> str:
        """Load JWT private key from file."""
        path = Path(self.JWT_PRIVATE_KEY_PATH)
        if path.exists():
            return path.read_text()
        return ""

    def get_jwt_public_key(self) -> str:
        """Load JWT public key from file."""
        path = Path(self.JWT_PUBLIC_KEY_PATH)
        if path.exists():
            return path.read_text()
        return ""


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()