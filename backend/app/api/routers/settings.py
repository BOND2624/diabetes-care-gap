from fastapi import APIRouter
from sqlalchemy import text

from app.access.system_settings import list_settings, put_settings
from app.api.dependencies import AdminOnly, CoordinatorOrAdmin, DbSession
from app.api.schemas.access import ServiceHealthOut, SettingOut, SettingsBulkUpdate
from app.core.config import get_settings as get_app_settings
from app.voice_agent.config import chat_model_settings, realtime_settings

router = APIRouter(prefix="/settings", tags=["settings"])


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
    """The database is probed for real. The realtime voice agent is reported as configured or
    not (its Azure OpenAI values); without it the Chat uses the approved-script agent."""
    try:
        db.execute(text("SELECT 1"))
        database = "healthy"
    except Exception:  # noqa: BLE001 - any failure means the database is not usable
        database = "down"
    realtime = realtime_settings(get_app_settings()).is_configured
    chat = chat_model_settings(get_app_settings()).is_configured
    return [
        ServiceHealthOut(service="Database", status=database),
        ServiceHealthOut(
            service="Chat agent (Azure OpenAI chat model)",
            status="configured" if chat else "not_configured",
        ),
        ServiceHealthOut(
            service="Browser call voice agent (Azure OpenAI realtime)",
            status="configured" if realtime else "not_configured",
        ),
    ]
