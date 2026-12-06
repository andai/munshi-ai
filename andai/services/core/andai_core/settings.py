"""andai-core settings, read from the process environment.

Every value comes from the environment the compose overlay (or a test) provides; nothing secret has
a default. Secrets are `SecretStr`, so they never appear in a repr or a log line.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


DEFAULT_BOT_NAME = "munshi.ai (recording)"
DEFAULT_DISCLOSURE_TEXT = (
    "munshi.ai is recording and transcribing this meeting for the organiser. "
    "To stop it, remove the munshi.ai bot from the call. Privacy notice:"
)

# The processing note a data export's account.json carries when the operator sets none
# (`ANDAI_EXPORT_PROCESSING_NOTE`): what is processed, why, and who receives it (DPDP s.11).
DEFAULT_PROCESSING_NOTE = (
    "This organisation uses munshi.ai to record, transcribe and summarise the meetings its members"
    " send the notetaker to. Recordings, transcripts and minutes are processed on services the"
    " organisation's operator runs and are not sent to third parties. Recipients: the members a"
    " meeting is shared with (by person or team), the organisation's owners and administrators,"
    " and the recap mail's recipients (the requester and the meeting's team)."
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(case_sensitive=False, extra="ignore")

    # Deployment posture: `dev` relaxes what only a developer machine may relax (an ephemeral
    # KEK, non-Secure cookies). Anything else is treated as production.
    andai_env: str = Field(default="dev", validation_alias="ANDAI_ENV")

    # The application connects as the RLS-bound app role; the owner URL is used only by migrations.
    db_url_app: SecretStr | None = Field(default=None, validation_alias="ANDAI_DB_URL_APP")
    db_url_owner: SecretStr | None = Field(default=None, validation_alias="ANDAI_DB_URL_OWNER")

    # Key-encryption key: base64 of 32 bytes, inline or in a file (one of the two). During a key
    # rotation the previous keys sit in the retired file, one base64 key per line; they open values
    # sealed under them but never seal (andai/docs/runbooks/key-rotation.md). Blank means unset.
    kek: SecretStr | None = Field(default=None, validation_alias="ANDAI_KEK")
    kek_file: Path | None = Field(default=None, validation_alias="ANDAI_KEK_FILE")
    kek_retired_file: Path | None = Field(default=None, validation_alias="ANDAI_KEK_RETIRED_FILE")

    # The meeting platform's admin-api (per-org principal provisioning).
    platform_admin_url: str = Field(
        default="http://admin-api:8001", validation_alias="PLATFORM_ADMIN_URL"
    )
    platform_admin_token: SecretStr | None = Field(
        default=None, validation_alias="PLATFORM_ADMIN_TOKEN"
    )
    # How many bots one org may have in meetings at once (its principal's cap on the platform).
    org_max_concurrent_bots: int = Field(
        default=3, ge=0, validation_alias="ANDAI_ORG_MAX_CONCURRENT_BOTS"
    )

    # The meeting platform's gateway (bots, meetings, transcripts), called with each org's own key.
    platform_gateway_url: str = Field(
        default="http://gateway:8000", validation_alias="PLATFORM_GATEWAY_URL"
    )

    # Fixed org defaults for every bot andai-core dispatches (a settings UI arrives later). The
    # timeouts are seconds; the platform takes milliseconds.
    # Empty means the default: "munshi.ai (recording)".
    bot_name_raw: str = Field(default="", max_length=100, validation_alias="ANDAI_BOT_NAME")
    default_language: Literal["en", "hi", "hinglish"] = Field(
        default="en", validation_alias="ANDAI_DEFAULT_LANGUAGE"
    )
    lobby_timeout_s: int = Field(default=600, gt=0, validation_alias="ANDAI_LOBBY_TIMEOUT_S")
    alone_timeout_s: int = Field(default=300, gt=0, validation_alias="ANDAI_ALONE_TIMEOUT_S")
    # The recording notice the bot posts in meeting chat once admitted; the privacy link follows it.
    # Empty means `DEFAULT_DISCLOSURE_TEXT`.
    disclosure_text_raw: str = Field(
        default="", max_length=500, validation_alias="ANDAI_DISCLOSURE_TEXT"
    )
    # Empty means the portal's own public `/privacy` page (a draft notice; signed-out visitors can
    # open it). An operator who hosts a reviewed notice elsewhere sets its URL here.
    privacy_notice_url_raw: str = Field(default="", validation_alias="ANDAI_PRIVACY_NOTICE_URL")
    # `off` keeps the meeting status reconciler from starting (tests, one-off CLI runs).
    reconciler: Literal["on", "off"] = Field(default="on", validation_alias="ANDAI_RECONCILER")

    # Outgoing mail (settings-only SMTP; Mailpit in development).
    smtp_host: str = Field(default="mailpit", validation_alias="SMTP_HOST")
    smtp_port: int = Field(default=1025, validation_alias="SMTP_PORT")
    smtp_user: str | None = Field(default=None, validation_alias="SMTP_USER")
    smtp_password: SecretStr | None = Field(default=None, validation_alias="SMTP_PASSWORD")
    smtp_from: str = Field(
        default="munshi.ai <no-reply@munshi.invalid>", validation_alias="SMTP_FROM"
    )
    smtp_starttls: bool = Field(default=False, validation_alias="SMTP_STARTTLS")

    # The language model minutes are written with (MOM-01, D-47): one deployment-wide
    # OpenAI-compatible route inside the perimeter. The base URL has no `/v1` (the client appends
    # `/v1/chat/completions`); empty turns minutes off. There is no default host.
    llm_base_url_raw: str = Field(default="", validation_alias="ANDAI_LLM_BASE_URL")
    llm_api_key: SecretStr | None = Field(default=None, validation_alias="ANDAI_LLM_API_KEY")
    llm_model: str = Field(default="", validation_alias="ANDAI_LLM_MODEL")
    llm_context_tokens: int = Field(
        default=32000, gt=0, validation_alias="ANDAI_LLM_CONTEXT_TOKENS"
    )
    llm_max_output_tokens: int = Field(
        default=4000, gt=0, validation_alias="ANDAI_LLM_MAX_OUTPUT_TOKENS"
    )
    llm_timeout_s: float = Field(default=120.0, gt=0, validation_alias="ANDAI_LLM_TIMEOUT_S")
    # The most transcript (estimated tokens) one minutes call carries; longer transcripts are
    # summarised in parts and merged, so that no call runs long enough for the route to cut it off.
    llm_part_tokens: int = Field(default=5000, ge=1000, validation_alias="ANDAI_LLM_PART_TOKENS")
    # The zone a meeting's local date is taken in (relative due dates resolve against it).
    default_timezone: str = Field(default="Asia/Kolkata", validation_alias="ANDAI_DEFAULT_TIMEZONE")

    # The shared secret the platform signs its system webhook with (`POST /internal/platform-events`,
    # `platform/webhook.py`); empty refuses every webhook (503).
    platform_webhook_secret: SecretStr | None = Field(
        default=None, validation_alias="ANDAI_PLATFORM_WEBHOOK_SECRET"
    )

    redis_url: str = Field(default="redis://redis:6379/1", validation_alias="REDIS_URL")

    # The only origin allowed to make state-changing browser requests.
    portal_origin: str = Field(
        default="http://127.0.0.1:13100", validation_alias="ANDAI_PORTAL_ORIGIN"
    )
    # Comma-separated hostnames or CIDRs whose X-Forwarded-For is believed.
    trusted_proxies_raw: str = Field(default="", validation_alias="ANDAI_TRUSTED_PROXIES")

    # Session lifetimes: a session ends after this long without a request (idle) or this long
    # after login (absolute), whichever comes first.
    session_idle_seconds: int = Field(
        default=12 * 3600, gt=0, validation_alias="ANDAI_SESSION_IDLE_SECONDS"
    )
    session_max_seconds: int = Field(
        default=7 * 24 * 3600, gt=0, validation_alias="ANDAI_SESSION_MAX_SECONDS"
    )
    # Emailed links: a password-reset link lives 30 minutes, an invite (and the first owner's
    # set-password link) 7 days.
    reset_ttl_seconds: int = Field(
        default=30 * 60, gt=0, validation_alias="ANDAI_RESET_TTL_SECONDS"
    )
    invite_ttl_seconds: int = Field(
        default=7 * 24 * 3600, gt=0, validation_alias="ANDAI_INVITE_TTL_SECONDS"
    )

    # Data exports (`andai_core.dpdp`): how many days a ready bundle can be downloaded, the most a
    # bundle's JSON part may hold (bytes, before compression), the operator's processing note
    # for account.json (empty: `DEFAULT_PROCESSING_NOTE`), and how many downloads one person may
    # have building at once.
    export_retention_days: int = Field(
        default=7, ge=1, le=30, validation_alias="ANDAI_EXPORT_RETENTION_DAYS"
    )
    export_max_bytes: int = Field(
        default=64 * 1024 * 1024, ge=1024, validation_alias="ANDAI_EXPORT_MAX_BYTES"
    )
    export_processing_note_raw: str = Field(
        default="", max_length=4000, validation_alias="ANDAI_EXPORT_PROCESSING_NOTE"
    )
    export_downloads_concurrent: int = Field(
        default=1, ge=1, le=10, validation_alias="ANDAI_EXPORT_DOWNLOADS_CONCURRENT"
    )

    @property
    def is_dev(self) -> bool:
        return self.andai_env.strip().lower() == "dev"

    @property
    def bot_name(self) -> str:
        return self.bot_name_raw.strip() or DEFAULT_BOT_NAME

    @property
    def disclosure_text(self) -> str:
        return self.disclosure_text_raw.strip() or DEFAULT_DISCLOSURE_TEXT

    @property
    def privacy_notice_url(self) -> str:
        return self.privacy_notice_url_raw.strip() or f"{self.portal_origin.rstrip('/')}/privacy"

    @property
    def export_processing_note(self) -> str:
        return self.export_processing_note_raw.strip() or DEFAULT_PROCESSING_NOTE

    @property
    def trusted_proxies(self) -> list[str]:
        return [p.strip() for p in self.trusted_proxies_raw.split(",") if p.strip()]

    @field_validator("kek_file", "kek_retired_file", mode="before")
    @classmethod
    def _blank_path_is_unset(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("default_timezone")
    @classmethod
    def _known_zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("ANDAI_DEFAULT_TIMEZONE is not an IANA time zone") from None
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
