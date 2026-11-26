"""Dashboard trend, capacity and AI metrics come from real saved calls."""

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import utc_now
from app.outreach import calls
from app.outreach.models import Conversation
from tests.conftest import API, add_slot
from tests.scenarios.test_saved_calls import VERIFIED, simulate

Headers = dict[str, str]


def test_saved_call_records_ai_metrics(db: Session, running: dict[str, object]) -> None:
    simulate(db, running, (*VERIFIED, "call me later"))
    conversation = db.scalars(select(Conversation)).one()
    assert conversation.ai_avg_latency_ms is not None
    assert conversation.prompt_tokens > 0 and conversation.completion_tokens > 0
    assert conversation.tokens_estimated is True  # the mock model cannot measure
    assert conversation.safety_check_passed is True


def test_tokens_are_what_the_model_was_asked_not_the_transcript_length(
    db: Session, running: dict[str, object]
) -> None:
    """Three model requests (greeting intent, verification, purpose intent) are counted; the
    long scripted replies the agent speaks are not model output and add nothing."""
    from app.ai.prompts import build_extraction_prompt
    from app.conversation.adapters.contracts import estimate_tokens

    simulate(db, running, (*VERIFIED, "call me later"))
    conversation = db.scalars(select(Conversation)).one()
    # Every request sends the instructions, so the prompt total is at least three of them.
    assert conversation.prompt_tokens >= 3 * estimate_tokens(build_extraction_prompt("intent"))
    # Each answer is a short JSON object.
    assert conversation.completion_tokens < 3 * 20


def test_safety_flag_that_was_escalated_passes_the_safety_check(
    db: Session, running: dict[str, object]
) -> None:
    simulate(db, running, (*VERIFIED, "should I take more insulin?"))
    assert db.scalars(select(Conversation)).one().safety_check_passed is True


def test_ai_performance_endpoint_is_no_longer_empty(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    simulate(db, running, (*VERIFIED, "no, not interested"))
    ai = client.get(f"{API}/dashboard/ai-performance", headers=coordinator_headers).json()
    assert ai["conversations"] == 1
    assert ai["prompt_tokens"] > 0
    assert ai["conversations_with_estimated_tokens"] == 1
    assert ai["safety_pass_rate"] == 1.0


def test_calls_per_day_fills_every_day(
    client: TestClient, db: Session, coordinator_headers: Headers, running: dict[str, object]
) -> None:
    member_id = running["member"].campaign_member_id
    calls.create_attempt(db, None, member_id)
    old = calls.create_attempt(db, None, member_id)
    old.dialed_at = utc_now() - timedelta(days=3)
    db.commit()

    days = client.get(
        f"{API}/dashboard/calls-per-day",
        params={"days": 7, "campaign_id": running["campaign_id"]},
        headers=coordinator_headers,
    ).json()
    assert len(days) == 7
    assert days[-1]["date"] == datetime.now(UTC).date().isoformat()
    assert [day["calls"] for day in days] == [0, 0, 0, 1, 0, 0, 1]


def test_capacity_counts_future_slots_by_status(
    client: TestClient, db: Session, coordinator_headers: Headers
) -> None:
    add_slot(db)
    capacity = client.get(f"{API}/dashboard/capacity", headers=coordinator_headers).json()
    assert capacity == {"available": 1, "reserved": 0, "booked": 0}
