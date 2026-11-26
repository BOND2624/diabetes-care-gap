from fastapi import APIRouter
from sqlalchemy import text

from app.access.system_settings import list_settings, put_setting, put_settings
from app.api.dependencies import AdminOnly, CoordinatorOrAdmin, DbSession
from app.api.schemas.access import ServiceHealthOut, SettingOut, SettingsBulkUpdate, SettingUpdate
from app.core.config import get_settings as get_app_settings

router = APIRouter(prefix="/settings", tags=["settings"])

# The external services the app depends on, and the setting that says each is configured.
AZURE_SERVICES = (
    ("Azure OpenAI", "azure_openai_endpoint"),
    ("Foundry voice agent", "foundry_project_endpoint"),
    ("Foundry telephony", "foundry_telephony_connection_name"),
    ("Azure AI Search", "azure_search_endpoint"),
    ("Azure Service Bus", "azure_service_bus_connection_string"),
)


def _all(db: DbSession) -> list[SettingOut]:
    return [
        SettingOut(setting_key=key, setting_value=value)
        for key, value in sorted(list_settings(db).items())
    ]


@router.get("")
def get_settings(db: DbSession, _: CoordinatorOrAdmin) -> list[SettingOut]:
    return _all(db)


@router.put("")
def update_settings(body: SettingsBulkUpdate, db: DbSession, admin: AdminOnly) -> list[SettingOut]:
    """Saves several settings at once, so a calling window can move in one step."""
    put_settings(db, admin.user_id, body.values)
    return _all(db)


@router.get("/health")
def service_health(db: DbSession, _: AdminOnly) -> list[ServiceHealthOut]:
    """Database is probed for real. Azure services are reported by mode, never guessed."""
    try:
        db.execute(text("SELECT 1"))
        database = "healthy"
    except Exception:  # noqa: BLE001 - any failure means the database is not usable
        database = "down"
    config = get_app_settings()
    health = [ServiceHealthOut(service="Database", status=database)]
    for name, field in AZURE_SERVICES:
        if config.provider_mode == "mock":
            status = "mock"
        else:
            status = "configured" if getattr(config, field) else "not_configured"
        health.append(ServiceHealthOut(service=name, status=status))
    return health


@router.put("/{key}")
def update_setting(key: str, body: SettingUpdate, db: DbSession, admin: AdminOnly) -> SettingOut:
    return SettingOut.model_validate(put_setting(db, admin.user_id, key, body.setting_value))
