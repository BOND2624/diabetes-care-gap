"""The outreach job message and its queue. Messages carry ids and the token, nothing else."""

from collections import deque
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class OutreachJob:
    campaign_id: str
    campaign_member_id: str
    patient_token: str
    # A callback the patient asked for, booked in the agent's calendar: retry spacing does not
    # apply to it (every other calling rule does).
    booked_callback: bool = False


class JobQueue(Protocol):
    def publish(self, job: OutreachJob) -> None: ...
    def receive(self) -> OutreachJob | None: ...


class InMemoryJobQueue:
    """Holds the queued calls until the worker makes them."""

    def __init__(self) -> None:
        self._jobs: deque[OutreachJob] = deque()

    def publish(self, job: OutreachJob) -> None:
        self._jobs.append(job)

    def receive(self) -> OutreachJob | None:
        return self._jobs.popleft() if self._jobs else None


_in_memory_queue = InMemoryJobQueue()


def get_job_queue() -> JobQueue:
    """One in-process queue: the calls are made inline, right after they are queued."""
    return _in_memory_queue
