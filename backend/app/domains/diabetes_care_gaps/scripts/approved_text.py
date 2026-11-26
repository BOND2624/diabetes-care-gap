"""Everything the scripted agent may say. English only. DRAFT: needs clinical or compliance
approval before use.

Written to sound like a friendly person from the clinic, not a recording: short sentences,
contractions, one question at a time. The safety lines (emergency, crisis) keep their exact
meaning and numbers.
"""

from app.domains.diabetes_care_gaps.seed.synthetic_slots import CLINIC_NAME

_ENGLISH = {
    "greeting": f"Hi, this is a call from {CLINIC_NAME} for {{first_name}}. "
    "Am I speaking with {first_name}?",
    "disclosure_and_verify": "Thanks! Just so you know, I'm a virtual assistant using artificial "
    "intelligence, and you can ask for a person any time. Before we go on, could you tell me "
    "your date of birth and ZIP code? It's just to protect your privacy.",
    "verify_retry": "Hmm, I wasn't able to match that. Could you say your date of birth and ZIP "
    "code once more?",
    "verify_failed": "I'm sorry, I wasn't able to confirm who I'm speaking with, so I can't go "
    "any further today. That's just to keep your information private. You can always reach us "
    "at the number on your member ID card.",
    "purpose": "Thank you! I'm calling because our records show you're due for {gap_words}, "
    "and I'd be happy to help you get it booked. Is now an okay time?",
    "purpose_retry": "Sorry, I didn't catch that. Would you like some help booking it now? You "
    "can say yes, no, or ask me to call back later.",
    "unclear_close": "I'm sorry, I'm having a bit of trouble understanding. A team member will "
    "call you back. Take care, goodbye.",
    "question_last_visit": "Okay. Have you already had this done in the last year?",
    "question_has_provider": "And do you have a doctor or clinic you usually see for this?",
    "barrier_question": "Is there anything that might make it hard to get to the appointment?",
    "barrier_ack": "Thanks for telling me, I'm sorry about that. I've noted it so our care team "
    "can help, and let's see if there's a time that works for you.",
    "offer_slots": "I can offer {slots}. Which one works best for you?",
    "offer_retry": "Sorry, which one would you like: the first, the second or the third?",
    "read_back": "Okay, that's {slot}. Does that sound right?",
    # Chat: concrete dates first (with how many times each has), then that day's times.
    "offer_dates": "The next days with free times are {dates}. Which day works for "
    "you?",
    "date_retry": "Sorry, which day would you like: {dates}?",
    # The times themselves are the buttons under this line: reading them all out is a wall of text.
    "offer_times": "Here are the free times on {day}. Which one would you like?",
    "time_retry": "Sorry, which time on {day} would you like? Just pick one of the times below.",
    "confirm_slot": "You selected {slot}. Shall I confirm this booking?",
    # Chat: a callback the patient chooses from the agent's free call times.
    "offer_call_dates": "Of course. I can call you back on: {dates}. Which day suits you?",
    "call_date_retry": "Sorry, which day should I call you back: {dates}?",
    "offer_call_times": "I can call you on {day} at: {times}. Which time suits you?",
    "call_time_retry": "Sorry, which time on {day}: {times}?",
    "callback_booked": "Thank you. We'll call you back on {when}. Goodbye.",
    # The call's time limit (7-minute warning, 10-minute stop): a person calls the patient back.
    "time_warning": "Just so you know, we have about {minutes} minutes left on this call.",
    "time_limit_offer": "I'm sorry, I can't hold the line any longer. Someone from our care team "
    "will call you back to finish this. I can arrange that call on: {dates}. Which day suits you?",
    "time_limit_close": "I'm sorry, I can't hold the line any longer. Someone from our care team "
    "will call you to find a good time. Goodbye.",
    "person_callback_booked": "Thank you. Someone from our care team will call you on {when}. "
    "Goodbye.",
    "slot_taken": "Oh, sorry, that time was just taken. Let me find you another one.",
    "booked": "You're all set for {slot}. Your confirmation number is {confirmation_id}. Thanks "
    "so much, and take care. Goodbye.",
    "no_capacity": "I'm sorry, I don't have an opening I can confirm right now. One of our "
    "schedulers will call you with some options. Goodbye.",
    "system_issue": "Sorry, we're having a system issue on our end, so I can't finish this right "
    "now. A team member will call you back. Goodbye.",
    "callback_ok": "No problem at all. We'll call you back at a better time. Goodbye.",
    "refusal_ok": "That's completely fine. Thanks for your time, and take care. Goodbye.",
    "self_report_ok": "Oh, good to know, thank you. We'll update our records, so you may not "
    "hear from us about this again. Goodbye.",
    "opt_out_ok": "Of course. I've taken you off our call list, so you won't get any more calls "
    "about this. Goodbye.",
    # The greeting: the same fixed lines as the realtime agent (app/voice_agent/greeting_gate.py).
    "wrong_person": "Oh, I'm sorry to bother you. Have a good day. Goodbye.",
    "third_party": "Okay, no problem. We'll try again another time. Thanks, goodbye.",
    "busy_ask_time": "No problem at all. When would be a better time to call you?",
    "busy_goodbye": "No worries, we'll try you again another time. Bye for now.",
    # Same lines as the realtime agent (app/voice_agent/call_conduct.py).
    "identity_explain": "I understand. I only use it to make sure I'm speaking with the right "
    "person, and I can't share any details without it. Could you tell me your date of birth, or "
    "would you rather we call another time?",
    "identity_declined": "No problem. If you'd like to talk to us, you can call our care team at "
    "{phone}. Goodbye.",
    "legitimacy": "That's a fair question. I'm an automated assistant calling from the "
    f"{CLINIC_NAME} care team. We'll never ask you for payment or bank details. If you'd rather, "
    "you can hang up and call us back at {phone}.",
    "visit_change_verify_first": "I can help with that once I've confirmed who I'm speaking with. "
    "Could you tell me your date of birth?",
    "visit_cancel": "No problem. Someone from our scheduling team will call you to cancel it. "
    "Thanks, goodbye.",
    "visit_move": "No problem. Someone from our scheduling team will call you to find a new time. "
    "Thanks, goodbye.",
    "abuse_warning": "I want to help, but I can't carry on if the conversation stays like this. "
    "Would you like to continue?",
    "abuse_goodbye": "I'm going to end the call now. If you'd like to talk to us, you can call our "
    "care team at {phone}. Goodbye.",
    "human_transfer": "Of course. Let me connect you with someone from our team.",
    "hold_for_human": "Please stay on the line, I'm connecting you with a team member now.",
    "clinical_transfer": "That's a really good question for a nurse, and I'm not able to give "
    "medical advice. I'll connect you with a nurse right now.",
    "emergency": "This sounds like an emergency. Please hang up and call 911 now. I can also "
    "connect you to a team member right now. Please stay on the line.",
    "crisis": "I'm really sorry you're feeling this way. You're not alone, and I want to make "
    "sure you get support right now. You can also call or text 988, the Suicide and Crisis "
    "Lifeline, any time, day or night. I'm connecting you with someone now, and I'll stay on "
    "the line.",
    # Sent the day before a booked visit (SMS or an automated call). No clinical content.
    "appointment_reminder": f"Hi {{first_name}}, it's {CLINIC_NAME} with a quick reminder "
    "about your visit {slot}. Your confirmation number is {confirmation_id}. If you need to "
    "change it, just call the number on your member ID card.",
}

# The only language: every call, chat and reminder is in English.
SCRIPTS = {"en": _ENGLISH}

GAP_PLAIN_WORDS = {
    "en": {
        "A1c": "a blood sugar test called an A1c",
        "Eye": "a yearly eye exam for people with diabetes",
        "KED": "a kidney health check",
        "PCP": "a follow-up visit with your primary care provider",
    },
}
