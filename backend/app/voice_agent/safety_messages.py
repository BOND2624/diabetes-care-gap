"""Fixed, pre-approved sentences that CODE (not the model) uses when it has to step in."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SafetyMessages:
    emergency_number: str
    care_team_phone: str

    def emergency(self) -> str:
        return (f"This sounds like it may be an emergency. Please hang up and call {self.emergency_number} "
                f"right away, or go to the nearest emergency room. I'm alerting our care team now.")

    def crisis(self) -> str:
        """Thoughts of self-harm: the same words as the approved-script agent's crisis line."""
        return ("I'm really sorry you're feeling this way. You're not alone, and I want to make sure you get "
                "support right now. You can call or text 988, the Suicide and Crisis Lifeline, any time, day or "
                "night. I'm connecting you with someone from our care team now.")

    def medical_advice_blocked(self) -> str:
        return ("That's a good question for a nurse. I can't give medical advice, but a nurse from your care team "
                "will call you back about it.")

    def nurse_will_call(self, then_ask: str = "") -> str:
        """The patient asked a medical question: the fixed nurse line, then the question the call was on."""
        return " ".join(part for part in (self.medical_advice_blocked(), then_ask) if part)

    def privacy_blocked(self) -> str:
        return "I'm happy to explain once I've confirmed who I'm speaking with, just to protect your privacy."

    def technical_difficulty(self) -> str:
        return (f"I'm so sorry, something's gone wrong on our end. Someone from our care team will call you "
                f"back, or you can reach us at {self.care_team_phone}. Goodbye.")

    # ---- closing lines the code says when the model hangs up without confirming the outcome
    def goodbye(self) -> str:
        return "Take care. Bye now."

    def thanks_goodbye(self) -> str:
        return "Thanks so much for your time. Take care, bye now."

    def callback_arranged_by_team(self) -> str:
        return "Someone from our care team will be in touch to set up a call at the time you asked for."

    def will_not_call_again(self) -> str:
        return "Of course, I understand. We won't call you about this again."

    def records_will_be_updated(self) -> str:
        return "Thanks for letting me know. Our care team will update your records."

    def navigator_will_help(self) -> str:
        return "A care navigator from our team will give you a call to help with that."

    def care_team_will_follow_up(self) -> str:
        return "Someone from our care team will follow up with you."

    def no_follow_up(self) -> str:
        return f"No problem at all. If you change your mind, just call our care team at {self.care_team_phone}."

    def nudge_failed(self) -> str:
        return "Sorry, I didn't quite catch that. Could you say it once more?"

    def connecting_to_team(self) -> str:
        return "Of course. I'll connect you with someone from our care team now."

    def time_limit_reached(self) -> str:
        return ("I'm sorry, I can't hold the line any longer. Someone from our care team will call you back to "
                "find a good time. Goodbye.")
