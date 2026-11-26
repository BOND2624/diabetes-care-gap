"""The clock the voice agent reads and speaks times on.

Appointment slots, the calling window and the agent's calendar are all kept on the server's own
clock (the clinic's local time). The agent must speak and read times on that SAME clock, or it
says "3:30" for a slot the app stores as 9:00. LOCAL names the server's clock when its IANA name
cannot be found (e.g. on Windows).
"""

from __future__ import annotations

import os
from datetime import datetime, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo

LOCAL = "local"


def as_zone(name: str | None) -> tzinfo:
    """The tzinfo for a zone name; LOCAL (or nothing) is the server's own clock."""
    if not name or name == LOCAL:
        return datetime.now().astimezone().tzinfo  # type: ignore[return-value]
    return ZoneInfo(name)


def is_valid(name: str) -> bool:
    try:
        as_zone(name)
    except (KeyError, ValueError):
        return False
    return True


def same_clock_as_server(name: str) -> bool:
    """Whether a zone shows the same time as the server right now."""
    now = datetime.now().astimezone()
    return now.utcoffset() == now.astimezone(as_zone(name)).utcoffset()


def _system_zone_names() -> list[str]:
    names = [os.environ.get("TZ", "")]
    timezone_file = Path("/etc/timezone")
    if timezone_file.is_file():
        names.append(timezone_file.read_text(encoding="utf-8").strip())
    localtime = Path("/etc/localtime")
    if localtime.is_symlink():
        target = str(localtime.resolve())
        if "zoneinfo/" in target:
            names.append(target.split("zoneinfo/", 1)[1])
    return [name.lstrip(":") for name in names if name]


def server_zone() -> str:
    """The server's IANA zone name when it can be found, else LOCAL."""
    for name in _system_zone_names():
        if name != LOCAL and is_valid(name) and same_clock_as_server(name):
            return name
    return LOCAL
