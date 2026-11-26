from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LOCAL_ONLY_TOKEN_SECRET = "local-development-only-token-secret-32b"

# Every value PROVIDER_MODE=azure needs: .env locally, Key Vault on Azure.
REQUIRED_FOR_AZURE = (
    "azure_openai_endpoint",
    "azure_openai_api_key",
    "azure_openai_deployment",
    "foundry_project_endpoint",
    "foundry_voice_agent_name",
    "foundry_hosted_agent_name",
    "foundry_telephony_connection_name",
    "foundry_telephony_caller_id",
    "azure_search_endpoint",
    "azure_search_api_key",
    "azure_search_index",
    "azure_service_bus_connection_string",
    "azure_service_bus_queue",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: Literal["local", "dev", "prod"] = "local"
    provider_mode: Literal["mock", "azure"] = "mock"
    domain_pack: str = "diabetes_care_gaps"
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/caregap"
    token_secret: str = LOCAL_ONLY_TOKEN_SECRET
    token_expire_minutes: int = 60
    cors_origins: list[str] = ["http://localhost:5173"]
    seed_admin_email: str = "admin@example.com"
    temporary_password_valid_hours: int = 24
    max_failed_logins: int = 5
    login_lockout_minutes: int = 15
    demo_docs_only: bool = False  # Swagger lists only the demo areas; see scripts/start-demo.ps1
    # When `python -m app.jobs schedule` runs each job, in the server's local time (HH:MM).
    # The calling run may be listed several times (comma separated) so that patients with a
    # morning, afternoon or evening calling window are each reached inside their window.
    daily_calls_at: str = "09:00,13:00,17:00"
    nightly_closure_at: str = "02:00"

    azure_openai_endpoint: str = ""
    azure_openai_api_key: str = ""
    azure_openai_deployment: str = ""
    azure_openai_api_version: str = "2024-10-21"
    foundry_project_endpoint: str = ""
    foundry_voice_agent_name: str = ""
    foundry_voice_agent_version: str = ""
    foundry_hosted_agent_name: str = ""
    foundry_telephony_connection_name: str = ""
    foundry_telephony_caller_id: str = ""
    azure_search_endpoint: str = ""
    azure_search_api_key: str = ""
    azure_search_index: str = ""
    azure_service_bus_connection_string: str = ""
    azure_service_bus_queue: str = ""
    applicationinsights_connection_string: str = ""

    # --- Voice agent (brought over from the voice-agent project) -------------------------------
    # Which conversation engine answers calls and chats:
    #   scripted  the approved-script orchestrator in app/conversation (offline, deterministic)
    #   realtime  the Azure OpenAI realtime agent in app/voice_agent (prompt + code-checked tools)
    #   auto      realtime when its AZURE_OPENAI_* realtime values are set, otherwise scripted
    agent_engine: Literal["auto", "scripted", "realtime"] = "auto"
    azure_openai_realtime_deployment: str = ""
    azure_openai_realtime_url: str = ""  # optional full wss:// URL instead of endpoint + deployment
    realtime_voice: str = "marin"
    realtime_transcription_model: str = "gpt-4o-transcribe"
    realtime_transcription_language: str = "en"
    realtime_turn_detection: str = "semantic_vad"
    realtime_vad_eagerness: str = "low"
    realtime_noise_reduction: str = "near_field"
    agent_name: str = "Asha"
    # The clinic's name is not a setting: it comes from the domain pack (its one clinic), so the
    # agent's introduction and the booked place always match. An old ORGANIZATION_NAME is ignored.
    care_team_phone: str = "1-800-555-0100"
    emergency_number: str = "911"
    # A call or chat lasts at most 10 minutes; at 7 minutes the agent says a few minutes are left.
    # At the limit it says it cannot hold any longer and a person calls the patient back.
    max_call_seconds: int = 600
    call_warning_seconds: int = 420
    # --- Email to the Admin (human in the loop) ---------------------------------------------------
    # When a call reaches its time limit a person must call the patient back: the Admin gets an
    # email. Recipients: ADMIN_ALERT_EMAILS (comma separated), or else every active Admin user.
    # Without SMTP_HOST nothing is sent: the email is saved as an .eml file in MAIL_OUTBOX_DIR
    # (double-click to open it in Outlook or Mail) and the Audit Log says "not sent".
    admin_alert_emails: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_starttls: bool = True
    mail_from: str = "care-outreach@localhost"
    mail_outbox_dir: str = "outbox"
    app_url: str = "http://localhost:5173"  # links in emails open the app here
    agent_reply_timeout_seconds: int = 60  # how long one chat message waits for the agent's reply
    # The clinic's clock (IANA name). Calling windows already follow the server clock; the agent
    # uses this name to read "tomorrow at 5 pm". Empty: the TZ environment variable, else UTC.
    clinic_timezone: str = ""
    # The phone line for real calls. Only "none" is wired today: chat is the channel in use.
    # See app/telephony/README.md for plugging in twilio / edesy (adapters from the voice agent).
    telephony_provider: str = "none"

    @model_validator(mode="after")
    def reject_local_secret_outside_local(self) -> "Settings":
        if self.environment != "local" and self.token_secret == LOCAL_ONLY_TOKEN_SECRET:
            raise ValueError("TOKEN_SECRET must be set outside the local environment")
        return self

    @model_validator(mode="after")
    def require_azure_values_in_azure_mode(self) -> "Settings":
        if self.provider_mode != "azure":
            return self
        missing = [name.upper() for name in REQUIRED_FOR_AZURE if not getattr(self, name)]
        if missing:
            raise ValueError(f"PROVIDER_MODE=azure is missing: {', '.join(missing)}")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
