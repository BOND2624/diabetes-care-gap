from datetime import date

from pydantic import BaseModel


class DashboardSummary(BaseModel):
    eligible: int
    excluded: int
    calls_made: int
    calls_connected: int
    connect_rate: float
    verified: int
    appointments_booked: int
    open_worklist: int
    gaps_by_type: dict[str, int]


class DayCount(BaseModel):
    date: date
    calls: int
    connected: int
