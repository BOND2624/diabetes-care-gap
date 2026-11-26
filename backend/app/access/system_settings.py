"""Key-value settings. Campaign creation reads these as defaults; call gates read retry spacing."""

from collections.abc import Callable
from datetime import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access.audit import log_audit
from app.access.models import SystemSetting
from app.core.database import stamp
from app.core.errors import ApiError

DEFAULT_SETTINGS = {
    "daily_call_limit": "100",
    "calling_window_start": "08:00",
    "calling_window_end": "21:00",
    "max_attempts": "3",
    "retry_spacing_hours": "24",
    # The voice agent's calendar: at most this many calls in any one hour (callbacks included).
    "agent_calls_per_hour": "10",
}


def _whole_number(low: int, high: int) -> Callable[[str], str]:
    def check(value: str) -> str:
        text = value.strip()
        if not text.isdigit() or not low <= int(text) <= high:
            raise ApiError(422, "invalid_setting", f"Enter a whole number from {low} to {high}")
        return str(int(text))

    return check


def _clock_time(value: str) -> str:
    try:
        parsed = time.fromisoformat(value.strip())
    except ValueError as error:
        raise ApiError(422, "invalid_setting", "Enter a time as HH:MM") from error
    return parsed.strftime("%H:%M")


# Only these keys exist. Each validator returns the normalised value or raises.
SETTING_RULES: dict[str, Callable[[str], str]] = {
    "daily_call_limit": _whole_number(1, 10000),
    "max_attempts": _whole_number(1, 10),
    "retry_spacing_hours": _whole_number(0, 168),
    "agent_calls_per_hour": _whole_number(1, 500),
    "calling_window_start": _clock_time,
    "calling_window_end": _clock_time,
}


def list_settings(db: Session) -> dict[str, str]:
    stored = db.scalars(select(SystemSetting)).all()
    return DEFAULT_SETTINGS | {row.setting_key: row.setting_value for row in stored}


def _check_window(current: dict[str, str]) -> None:
    if current["calling_window_start"] >= current["calling_window_end"]:
        raise ApiError(422, "invalid_calling_window", "The calling window must end after it starts")


def _validated(key: str, value: str) -> str:
    rule = SETTING_RULES.get(key)
    if rule is None:
        raise ApiError(404, "unknown_setting", f"There is no setting called {key}")
    return rule(value)


def _store(db: Session, actor_id: str, key: str, value: str, previous: str) -> SystemSetting:
    setting = db.get(SystemSetting, key)
    if setting is None:
        setting = SystemSetting(setting_key=key, setting_value=value)
        db.add(setting)
    setting.setting_value = value
    stamp(setting, actor_id)
    if previous != value:
        log_audit(
            db, actor_id, "setting.update", "system_setting", key, f"{key}: {previous} -> {value}"
        )
    return setting


def put_setting(db: Session, actor_id: str, key: str, value: str) -> SystemSetting:
    return put_settings(db, actor_id, {key: value})[0]


def put_settings(db: Session, actor_id: str, values: dict[str, str]) -> list[SystemSetting]:
    """Validates every value, and the calling window as a whole, before anything is saved."""
    if not values:
        raise ApiError(422, "no_settings", "Send at least one setting")
    cleaned = {key: _validated(key, value) for key, value in values.items()}
    current = list_settings(db)
    _check_window(current | cleaned)
    return [_store(db, actor_id, key, value, current[key]) for key, value in cleaned.items()]


def retry_spacing_hours(db: Session) -> int:
    return int(list_settings(db)["retry_spacing_hours"])


def agent_calls_per_hour(db: Session) -> int:
    return int(list_settings(db)["agent_calls_per_hour"])
