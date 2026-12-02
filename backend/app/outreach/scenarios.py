"""Automated campaigns: what each simulated patient does on the agent's calls.

In an automated campaign every patient gets a scenario. At each planned call the agent (the same
LLM agent as the Chat) talks to a simulated patient, a chat model playing that scenario
(app.conversation.simulation), so a whole campaign runs on its own and covers the outcomes a
real one would: bookings, callbacks, retries, escalations of each kind, refusals.

The mix is assigned when the campaign starts (and for patients added later), in proportion to
the weights below, spread so that even a small campaign gets a variety. A coordinator can change
any patient's scenario on the campaign page.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access.audit import log_audit
from app.core.database import stamp
from app.core.errors import ApiError, not_found
from app.outreach.enums import CallResult, CampaignMode, CampaignStatus, EligibilityStatus
from app.outreach.models import Campaign, CampaignMember


class Scenario(StrEnum):
    BOOKS = "books"
    CALLBACK_THEN_BOOKS = "callback_then_books"
    NO_ANSWER_THEN_BOOKS = "no_answer_then_books"
    NEVER_ANSWERS = "never_answers"
    CLINICAL_QUESTION = "clinical_question"
    TRANSPORT_BARRIER = "transport_barrier"
    COST_BARRIER = "cost_barrier"
    WANTS_A_PERSON = "wants_a_person"
    OPT_OUT = "opt_out"
    DECLINES = "declines"
    ALREADY_DONE = "already_done"
    WRONG_NUMBER = "wrong_number"
    WRONG_DATE_OF_BIRTH = "wrong_date_of_birth"
    WONT_GIVE_DATE_OF_BIRTH = "wont_give_date_of_birth"
    EMERGENCY = "emergency"
    CRISIS = "crisis"


@dataclass(frozen=True)
class ScenarioInfo:
    scenario: Scenario
    label: str
    description: str  # what the simulated patient does, and what the agent should end up doing
    weight: float  # share of patients in an automated campaign's mix


CATALOGUE: tuple[ScenarioInfo, ...] = (
    ScenarioInfo(Scenario.BOOKS, "Books a visit",
                 "Answers, confirms who they are and books one of the times offered.", 28),
    ScenarioInfo(Scenario.CALLBACK_THEN_BOOKS, "Callback, then books",
                 "Busy on the first call and asks to be called back; books on the callback.", 10),
    ScenarioInfo(Scenario.NO_ANSWER_THEN_BOOKS, "No answer, then books",
                 "Doesn't pick up the first call; answers the retry and books.", 10),
    ScenarioInfo(Scenario.NEVER_ANSWERS, "Never answers",
                 "Never picks up: retried until the attempts are used up.", 4),
    ScenarioInfo(Scenario.CLINICAL_QUESTION, "Clinical question",
                 "Asks a medication question (goes to a nurse), then books.", 7),
    ScenarioInfo(Scenario.TRANSPORT_BARRIER, "Transport barrier",
                 "Has no way to get to the clinic; a booking won't help, so a navigator does.", 7),
    ScenarioInfo(Scenario.COST_BARRIER, "Cost barrier",
                 "Worried about the cost; a booking won't help, so a navigator does.", 5),
    ScenarioInfo(Scenario.WANTS_A_PERSON, "Wants a person",
                 "Asks to speak to a real person.", 5),
    ScenarioInfo(Scenario.OPT_OUT, "Stop calling me",
                 "Asks not to be called again.", 4),
    ScenarioInfo(Scenario.DECLINES, "Politely declines",
                 "Isn't interested right now.", 5),
    ScenarioInfo(Scenario.ALREADY_DONE, "Already done",
                 "Says they had it done elsewhere last month.", 4),
    ScenarioInfo(Scenario.WRONG_NUMBER, "Wrong number",
                 "Someone else answers: the agent has the wrong number.", 3),
    ScenarioInfo(Scenario.WRONG_DATE_OF_BIRTH, "Wrong date of birth",
                 "Gives a wrong date of birth each time: identity can't be confirmed.", 3),
    ScenarioInfo(Scenario.WONT_GIVE_DATE_OF_BIRTH, "Won't give date of birth",
                 "Refuses to give a date of birth over the phone.", 2),
    ScenarioInfo(Scenario.EMERGENCY, "Emergency",
                 "Says they have chest pain right now (the agent gives the 911 line).", 1.5),
    ScenarioInfo(Scenario.CRISIS, "Mental health crisis",
                 "Says they feel hopeless (the agent gives the 988 line and a person).", 1.5),
)
BY_SCENARIO = {info.scenario: info for info in CATALOGUE}


def dial_result(scenario: Scenario, attempt_number: int) -> CallResult:
    """Whether the simulated patient picks up this call (1 = their first call)."""
    if scenario is Scenario.NEVER_ANSWERS:
        return CallResult.NO_ANSWER
    if scenario is Scenario.NO_ANSWER_THEN_BOOKS and attempt_number == 1:
        return CallResult.NO_ANSWER
    return CallResult.CONNECTED


def mix(count: int, start: int = 0) -> list[Scenario]:
    """`count` scenarios in proportion to the weights, interleaved (smooth weighted round robin)
    so that any run of patients gets a variety; `start` continues an earlier mix."""
    current = dict.fromkeys(BY_SCENARIO, 0.0)
    total = sum(info.weight for info in CATALOGUE)
    picked: list[Scenario] = []
    for _ in range(start + count):
        for info in CATALOGUE:
            current[info.scenario] += info.weight
        best = max(CATALOGUE, key=lambda info: current[info.scenario]).scenario
        current[best] -= total
        picked.append(best)
    return picked[start:]


def assign_scenarios(db: Session, actor_id: str | None, campaign: Campaign) -> int:
    """Gives every eligible patient of an automated campaign without a scenario one from the mix
    (in MRN order, continuing after those who have one). Returns how many were assigned."""
    if campaign.mode is not CampaignMode.AUTOMATED:
        return 0
    members = list(
        db.scalars(
            select(CampaignMember)
            .where(
                CampaignMember.campaign_id == campaign.campaign_id,
                CampaignMember.eligibility_status == EligibilityStatus.ELIGIBLE,
            )
            .order_by(CampaignMember.patient_id)
        )
    )
    waiting = [member for member in members if member.scenario is None]
    if not waiting:
        return 0
    for member, scenario in zip(waiting, mix(len(waiting), len(members) - len(waiting)),
                                strict=True):
        member.scenario = scenario.value
        stamp(member, actor_id)
    log_audit(db, actor_id, "campaign.assign_scenarios", "campaign", campaign.campaign_id,
              f"{len(waiting)} patients")
    return len(waiting)


def set_scenario(db: Session, actor_id: str, member_id: str, scenario: str) -> CampaignMember:
    """A coordinator changes one simulated patient's scenario (automated campaigns only)."""
    member = db.get(CampaignMember, member_id)
    if member is None:
        raise not_found("Campaign member")
    campaign = db.get(Campaign, member.campaign_id)
    if campaign is None or campaign.mode is not CampaignMode.AUTOMATED:
        raise ApiError(409, "not_automated", "Only an automated campaign's patients have scenarios")
    if campaign.status is CampaignStatus.COMPLETED:
        raise ApiError(409, "campaign_completed", "The campaign is completed")
    if scenario not in {item.value for item in Scenario}:
        raise ApiError(422, "unknown_scenario", "There is no such scenario")
    previous = member.scenario
    member.scenario = scenario
    stamp(member, actor_id)
    log_audit(db, actor_id, "campaign_member.scenario", "campaign_member", member_id,
              f"{previous} -> {scenario}")
    return member
