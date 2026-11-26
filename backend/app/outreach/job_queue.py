"""The outreach job message and its queue. Messages carry ids and the token, nothing else."""

from collections import deque
from dataclasses import dataclass
from typing import Protocol

from app.core.config import get_settings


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
    """Used in mock mode and tests."""

    def __init__(self) -> None:
        self._jobs: deque[OutreachJob] = deque()

    def publish(self, job: OutreachJob) -> None:
        self._jobs.append(job)

    def receive(self) -> OutreachJob | None:
        return self._jobs.popleft() if self._jobs else None


class ServiceBusJobQueue:
    """Azure Service Bus implementation. Built with the `dev` environment."""

    def publish(self, job: OutreachJob) -> None:
        raise NotImplementedError("Azure Service Bus publisher is not built yet")

    def receive(self) -> OutreachJob | None:
        raise NotImplementedError("Azure Service Bus consumer is not built yet")


_in_memory_queue = InMemoryJobQueue()


def get_job_queue() -> JobQueue:
    if get_settings().provider_mode == "azure":
        return ServiceBusJobQueue()
    return _in_memory_queue
