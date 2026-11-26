"""All endpoints, under /api/v1."""

from types import ModuleType

from fastapi import APIRouter

from app.api.routers import (
    appointments,
    audit,
    auth,
    campaigns,
    chat,
    dashboard,
    lookups,
    outreach,
    patient_call,
    patients,
    settings,
    users,
    worklist,
)
from app.core.config import get_settings

AREAS_SHOWN_IN_DEMO = (auth, users, patients, campaigns, outreach, chat)


def shown_in_docs(area: ModuleType, demo_docs_only: bool) -> bool:
    """Only changes what Swagger lists: hidden areas keep working for the frontend."""
    return not demo_docs_only or area in AREAS_SHOWN_IN_DEMO


api_router = APIRouter(prefix="/api/v1")
for area in (
    auth,
    users,
    settings,
    audit,
    lookups,
    patients,
    campaigns,
    outreach,
    worklist,
    appointments,
    dashboard,
    patient_call,
    chat,
):
    api_router.include_router(
        area.router,
        include_in_schema=shown_in_docs(area, get_settings().demo_docs_only),
    )
