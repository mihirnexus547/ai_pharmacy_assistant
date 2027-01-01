"""
Application configuration.

Loads all environment variables from the `.env` file using
Pydantic Settings and exposes a singleton `settings`
object for use throughout the application.
"""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Application settings loaded from environment variables.
    """

    # ==========================
    # Application
    # ==========================
    APP_NAME: str = "AI Pharmacy Assistant"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False

    # ==========================
    # Database
    # ==========================
    DATABASE_URL: str = "sqlite:///pharmacy.db"

    # ==========================
    # LLM
    # ==========================
    GEMINI_API_KEY: str = ""
    PRESCRIPTION_MODEL: str = "gemini-3.5-flash-lite"
    PRESCRIPTION_UPLOADS: bool = False
    VAPID_PRIVATE_KEY: str = ""
    VAPID_PUBLIC_KEY: str = ""
    VAPID_SUBJECT: str = ""
    GROQ_API_KEY: str = ""

    GEMINI_MODEL: str = "gemini-3.5-flash-lite"


    LLM_TEMPERATURE: float = 0.2

    MAX_TOKENS: int = 512

    # ==========================
    # STT (Optional for now)
    # ==========================
    DEEPGRAM_API_KEY: str = ""

    # ==========================
    # TTS (Optional for now)
    # ==========================
    ELEVENLABS_API_KEY: str = ""

    # ==========================
    # Logging
    # ==========================
    LOG_LEVEL: str = "INFO"

    # Optional Twilio Verify. Voice credentials alone do not enable OTP.
    TWILIO_ACCOUNT_SID: str = Field(default="", repr=False)
    TWILIO_AUTH_TOKEN: str = Field(default="", repr=False)
    TWILIO_VERIFY_SERVICE_SID: str = Field(default="", repr=False)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    """
    Returns a cached Settings instance.
    """
    return Settings()


settings = get_settings()
