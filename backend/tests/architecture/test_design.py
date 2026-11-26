"""Design decisions that must not drift."""

from pathlib import Path

import app.access.models  # noqa: F401
import app.outreach.models  # noqa: F401
from app.core.database import Base

BACKEND = Path(__file__).resolve().parents[2]
EXPECTED_TABLES = {
    "app_users",
    "system_settings",
    "audit_events",
    "care_gap_types",
    "patients",
    "patient_care_gaps",
    "campaigns",
    "campaign_care_gaps",
    "campaign_members",
    "outreach_attempts",
    "conversations",
    "conversation_turns",
    "call_outcome_codes",
    "call_outcomes",
    "worklist_items",
    "appointments",
    "appointment_slots",
}


def test_database_has_exactly_the_17_agreed_tables() -> None:
    assert set(Base.metadata.tables) == EXPECTED_TABLES


def test_every_table_has_audit_columns() -> None:
    for table in Base.metadata.tables.values():
        assert {"updated_by", "updated_at"} <= set(table.columns.keys()), table.name


def test_replaced_azure_services_are_not_used() -> None:
    sources = [*BACKEND.joinpath("app").rglob("*.py"), BACKEND / "pyproject.toml"]
    replaced = ("azure_speech", "speechservice", "azure_communication")
    offenders = [
        source.name
        for source in sources
        if any(name in source.read_text(encoding="utf-8").lower() for name in replaced)
    ]
    assert not offenders


def test_langgraph_is_not_used() -> None:
    sources = [*BACKEND.joinpath("app").rglob("*.py"), BACKEND / "pyproject.toml"]
    offenders = [
        source.name
        for source in sources
        if "langgraph" in source.read_text(encoding="utf-8").lower()
    ]
    assert not offenders
