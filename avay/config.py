import os
import re
from dataclasses import dataclass
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Settings:
    database_url: str = "sqlite:///avay.db"
    public_url: str = "http://localhost:8000"
    mode: str = "development"
    telegram_token: str = ""
    telegram_username: str = ""
    telegram_secret: str = ""
    credential_key: str = ""
    support_email: str = ""
    operator_name: str = ""
    operator_contact: str = ""

    def __post_init__(self):
        origin = urlsplit(self.public_url)
        if (
            self.mode not in {"development", "production", "test"}
            or origin.scheme not in {"http", "https"}
            or not origin.hostname
            or origin.username
            or origin.password
            or origin.path
            or origin.query
            or origin.fragment
        ):
            raise ValueError(
                "APP_ENV and PUBLIC_URL must identify a valid environment and origin"
            )
        if self.mode == "production" and (
            origin.scheme != "https"
            or not self.database_url.startswith("postgresql+psycopg://")
        ):
            raise ValueError("Production requires HTTPS and PostgreSQL")
        if self.mode == "production" and not all(
            (self.operator_name, self.operator_contact, self.support_email)
        ):
            raise ValueError(
                "Production requires published operator identity and support contact"
            )
        if self.telegram_username and not re.fullmatch(
            r"[A-Za-z0-9_]{5,32}", self.telegram_username
        ):
            raise ValueError("Invalid Telegram bot username")
        if any(
            (self.telegram_token, self.telegram_secret, self.telegram_username)
        ) and (
            not self.telegram_username
            or not re.fullmatch(
                r"[0-9]{5,16}:[A-Za-z0-9_-]{20,100}", self.telegram_token
            )
            or not re.fullmatch(r"[A-Za-z0-9_-]{32,256}", self.telegram_secret)
        ):
            raise ValueError(
                "Set the Telegram username, bot token and webhook secret together"
            )

    @property
    def secure(self):
        return self.public_url.startswith("https://")

    @property
    def host(self):
        return urlsplit(self.public_url).hostname

    @classmethod
    def from_env(cls):
        return cls(
            database_url=os.getenv("DATABASE_URL", cls.database_url),
            public_url=os.getenv("PUBLIC_URL", cls.public_url).rstrip("/"),
            mode=os.getenv("APP_ENV", cls.mode),
            telegram_token=os.getenv("TELEGRAM_BOT_TOKEN", ""),
            telegram_username=os.getenv("TELEGRAM_BOT_USERNAME", ""),
            telegram_secret=os.getenv("TELEGRAM_WEBHOOK_SECRET", ""),
            credential_key=os.getenv("PROVIDER_CREDENTIAL_KEY", ""),
            support_email=os.getenv("SUPPORT_EMAIL", ""),
            operator_name=os.getenv("OPERATOR_NAME", ""),
            operator_contact=os.getenv("OPERATOR_CONTACT", ""),
        )
