import os
from dataclasses import dataclass, field


def _env(name: str, default: str = ""):
    return field(default_factory=lambda: os.getenv(name, default))


@dataclass(frozen=True)
class Settings:
    database_url: str = _env("DATABASE_URL", "postgresql://earshot_app:earshot@localhost:5432/earshot")
    project: str = _env("GOOGLE_CLOUD_PROJECT", "earshot-local")
    location: str = _env("GOOGLE_CLOUD_LOCATION", "asia-south1")
    topic: str = _env("PUBSUB_TOPIC", "conversation-ingested")
    bucket: str = _env("TRANSCRIPT_BUCKET", "earshot-transcripts")
    jwt_secret: str = _env("JWT_SECRET")
    analyzer: str = _env("ANALYZER", "rules")  # "rules" or "gemini"
    gemini_model: str = _env("GEMINI_MODEL")   # required when ANALYZER=gemini
    # Set in the cloud: /pubsub and /internal then accept only Google-signed tokens
    # for this audience, issued to one of these service accounts.
    push_audience: str = _env("PUSH_AUDIENCE")
    push_accounts: str = _env("PUSH_SERVICE_ACCOUNTS")
    # Local stack and emulators only. Without it, a missing PUSH_AUDIENCE refuses every call.
    allow_unsigned_push: str = _env("ALLOW_UNSIGNED_PUSH")
    max_attempts: int = field(default_factory=lambda: int(os.getenv("MAX_ATTEMPTS", "5")))


settings = Settings()
