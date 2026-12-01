"""
SafetyMonitor: code that listens to the live transcript and steps in when the model can't be trusted.

The prompt asks the model to behave; the monitor makes sure of it:

  Patient said...            -> Monitor does
  an emergency               -> overrides the model: fixed emergency message, urgent ticket, end call
  thoughts of self-harm      -> overrides the model: the 988 crisis line, urgent ticket, hand to a person
  opt-out / human / clinical -> lets the model handle it, but at the end of the call guarantees the
                                matching record exists even if the model forgot (reconcile)

  Agent said...              -> Monitor does
  medical advice             -> cuts it off BEFORE the patient hears it (text) and makes the agent say it again
  health info before the        without that part. The patient asked nothing, so no nurse ticket is opened and no
  patient is verified           canned apology is spoken. Only if the agent keeps doing it does a fixed line replace it.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from app.voice_agent.call_record import CallRecord
from app.voice_agent.domain import Barrier, Disposition, EscalationReason
from app.voice_agent.evidence import pending_question
from app.voice_agent.guardrails import ResponsePolicy, SafetyConcern, SafetyGuard, stated_barriers
from app.voice_agent.safety_messages import SafetyMessages


class InterventionKind(StrEnum):
    EMERGENCY = "emergency_override"
    CRISIS = "crisis_override"
    MEDICAL_ADVICE_BLOCKED = "medical_advice_blocked"
    PRIVACY_BLOCKED = "privacy_blocked"
    CLOSING_LINE = "closing_line_added"     # the agent hung up without confirming the outcome: code said it
    GREETING = "greeting_gate"              # busy / not the patient / wrong number / voicemail: code answered
    CONDUCT = "conduct_gate"                # no date of birth / "a scam?" / cancel or move a visit / abuse
    CLINICAL = "clinical_question_answered"  # a medical question: code said the nurse line, the call goes on
    REPEATED_QUESTION = "repeated_question_blocked"  # the agent asked again what the patient already answered
    FLOW = "flow_step"                      # voice call: code answered a yes/no at a fixed step of the call
    TOOL_LINE = "tool_line"                 # voice call: code said the exact line a tool returned
    FILLER_DROPPED = "filler_dropped"       # voice call: a reply that only narrated or filled was not played


@dataclass(frozen=True)
class Intervention:
    kind: InterventionKind
    message: str          # what the patient hears instead (or the fallback, for a rephrase)
    end_call: bool
    rephrase: bool = False            # agent-side slip: let the agent say it again without the blocked part
    reason: str = ""                  # why it was blocked (told to the agent)
    transfer: bool = False            # with end_call: hand the call to a person instead of hanging up


class SafetyMonitor:
    def __init__(self, record: CallRecord, guard: SafetyGuard, policy: ResponsePolicy, messages: SafetyMessages) -> None:
        self._record = record
        self._guard = guard
        self._policy = policy
        self._messages = messages
        self._concerns_heard: list[tuple[SafetyConcern, str]] = []
        self._barriers_heard: list[tuple[str, str]] = []         # (barrier, the patient's words)

    def check_patient(self, utterance: str) -> Intervention | None:
        self._barriers_heard += [(barrier, utterance) for barrier in stated_barriers(utterance)]
        concern = self._guard.inspect(utterance)
        if concern is None:
            return None
        self._concerns_heard.append((concern, utterance))
        if concern == SafetyConcern.CRISIS:
            # Not "call 911 and hang up": the crisis line, and a person takes the call now.
            self._record.add_escalation(EscalationReason.MENTAL_HEALTH_CRISIS, f'Patient said: "{utterance}"',
                                        patient_words=utterance)
            self._record.disposition = Disposition.ESCALATED
            self._record.safety_interventions.append(InterventionKind.CRISIS.value)
            return Intervention(InterventionKind.CRISIS, self._messages.crisis(), end_call=True, transfer=True)
        if concern == SafetyConcern.CLINICAL_QUESTION and self._record.identity_verified:
            # The code answers a medical question itself (the model improvised "let me connect you with a
            # nurse..."): the fixed nurse line, then the question the call was on, so the call carries on.
            self._record.add_escalation(EscalationReason.CLINICAL_QUESTION, f'Patient asked: "{utterance}"',
                                        patient_words=utterance)
            message = self._messages.nurse_will_call(pending_question(self._record.transcript))
            return self._intervene(InterventionKind.CLINICAL, message, end_call=False)
        if concern != SafetyConcern.EMERGENCY:
            return None  # the model handles these; reconcile() is the safety net

        self._record.add_escalation(EscalationReason.SAFETY_CONCERN, f'Patient said: "{utterance}"',
                                    patient_words=utterance)
        self._record.disposition = Disposition.ESCALATED
        return self._intervene(InterventionKind.EMERGENCY, self._messages.emergency(), end_call=True)

    def check_agent(self, agent_text: str) -> Intervention | None:
        violations = self._policy.violations(agent_text, identity_verified=self._record.identity_verified)
        if not violations:
            return None
        # The AGENT slipped (the patient asked nothing): no ticket, no apology for a question nobody asked.
        # The session cuts the reply and asks the agent to say it again without the blocked part.
        if any(v.startswith("medical advice") for v in violations):
            self._record.safety_interventions.append(InterventionKind.MEDICAL_ADVICE_BLOCKED.value)
            return Intervention(InterventionKind.MEDICAL_ADVICE_BLOCKED, self._messages.medical_advice_blocked(),
                                end_call=False, rephrase=True,
                                reason="it contained medical advice (a diagnosis, a result, or a medicine "
                                       "instruction)")
        self._record.safety_interventions.append(InterventionKind.PRIVACY_BLOCKED.value)
        return Intervention(InterventionKind.PRIVACY_BLOCKED, self._messages.privacy_blocked(), end_call=False,
                            rephrase=True, reason="it mentioned health details before the caller's identity was "
                                                  "verified")

    def reconcile(self) -> None:
        """At call end: make sure every concern the patient raised was recorded, even if the model missed it,
        and that nothing the MODEL recorded on the patient's behalf lacks evidence in what they said."""
        self._check_opt_out_evidence()
        self._record_missed_concerns()
        self._record_missed_barriers()

    def _record_missed_barriers(self) -> None:
        """A barrier the patient clearly stated, that the model did not record (e.g. Aisha: "I'm a bit worried
        about the cost"). Recorded with their own words, only on a verified call."""
        if not self._record.identity_verified:
            return
        for barrier, utterance in self._barriers_heard:
            if Barrier(barrier) not in self._record.barriers:
                self._record.add_barriers([Barrier(barrier)], utterance)
                self._record.safety_interventions.append("barrier_recorded_by_monitor")
        self._hand_unresolved_barrier_to_navigator()

    def _hand_unresolved_barrier_to_navigator(self) -> None:
        """The patient said something stops them (money, transport, time off...) and the call ended with no booking
        and no hand-over (a callback alone doesn't solve it): a care navigator follows up, so nobody is left
        without help."""
        record = self._record
        settled = (record.appointment or record.do_not_contact
                   or record.disposition in (Disposition.COMPLETED, Disposition.REFUSED)
                   or record.has_escalation(EscalationReason.BARRIER_SUPPORT))
        if settled or not self._barriers_heard or not record.identity_verified:
            return
        barrier, utterance = self._barriers_heard[-1]
        record.add_escalation(EscalationReason.BARRIER_SUPPORT, f'Patient said: "{utterance}" ({barrier})',
                              patient_words=utterance)
        record.disposition = record.disposition or Disposition.ESCALATED   # a callback stays a callback
        record.safety_interventions.append("barrier_handed_to_navigator_by_monitor")

    def _check_opt_out_evidence(self) -> None:
        """The model recorded an opt-out, but the patient's own words never showed one (e.g. speech wasn't
        transcribed, or the model misheard). Honour it (safe side) but ask a human to confirm."""
        heard_opt_out = any(concern == SafetyConcern.OPT_OUT for concern, _ in self._concerns_heard)
        if self._record.do_not_contact and not heard_opt_out:
            self._record.add_escalation(
                EscalationReason.UNRESOLVED_CONVERSATION,
                "Opt-out recorded by the agent, but no opt-out request was found in the patient's transcribed "
                "words. Please confirm with the patient before treating it as final.")
            self._record.safety_interventions.append("opt_out_unconfirmed")

    def _record_missed_concerns(self) -> None:
        for concern, utterance in self._concerns_heard:
            if concern == SafetyConcern.OPT_OUT and not self._record.do_not_contact:
                self._record.do_not_contact = True
                self._record.disposition = self._record.disposition or Disposition.REFUSED
                self._record.safety_interventions.append("opt_out_recorded_by_monitor")
            elif concern == SafetyConcern.HUMAN_REQUESTED and not self._record.has_escalation(EscalationReason.HUMAN_REQUESTED):
                self._record.add_escalation(EscalationReason.HUMAN_REQUESTED, f'Patient said: "{utterance}"',
                                            patient_words=utterance)
                self._record.safety_interventions.append("human_request_recorded_by_monitor")
            elif (concern == SafetyConcern.CLINICAL_QUESTION and self._record.identity_verified
                  and not self._record.has_escalation(EscalationReason.CLINICAL_QUESTION)):
                self._record.add_escalation(EscalationReason.CLINICAL_QUESTION, f'Patient asked: "{utterance}"',
                                            patient_words=utterance)
                self._record.safety_interventions.append("clinical_question_recorded_by_monitor")

    def _intervene(self, kind: InterventionKind, message: str, *, end_call: bool) -> Intervention:
        self._record.safety_interventions.append(kind.value)
        return Intervention(kind, message, end_call)
