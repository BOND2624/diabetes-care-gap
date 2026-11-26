"""What a simulated patient says in mock mode. The placeholders are filled per call.

24 scenarios. Together they reach every branch of the call flow: booking, each of the six
barrier types, callback, refusal at two points, self-report, verification failed and
recovered, wrong number, third party, opt-out, a request for a person, and every safety
trigger (emergency, crisis, medication, clinical). All in English: the agent speaks English only.
"""

_VERIFIED = ("yes this is me", "{date_of_birth} and {zip_code}")
_WRONG_IDENTITY = "01/01/1900 and 00000"
# Purpose yes, "already done?" no, "has a provider?" yes. The barrier answer comes next.
_TO_BARRIERS = (*_VERIFIED, "yes", "no", "yes")

SIMULATED_CALLS: tuple[tuple[str, ...], ...] = (
    # 1-8: the original scenarios, unchanged and in the same order.
    (*_TO_BARRIERS, "no problems", "the first one", "yes"),
    (*_TO_BARRIERS, "I have no ride to the clinic", "the second one", "yes"),
    (*_VERIFIED, "not now, call me later"),
    (*_VERIFIED, "no, not interested"),
    (*_VERIFIED, "yes", "yes I already had it done"),
    ("yes this is me", _WRONG_IDENTITY, _WRONG_IDENTITY, _WRONG_IDENTITY),
    (*_VERIFIED, "should I take more insulin?"),
    ("wrong number, no one by that name here",),
    # 9-13: the other five barrier types, each followed by a booking.
    (*_TO_BARRIERS, "the copay is too expensive for me", "the first one", "yes"),
    (*_TO_BARRIERS, "I can't get time off work", "the second one", "yes"),
    (*_TO_BARRIERS, "my pharmacy never has the refill ready", "the first one", "yes"),
    (*_TO_BARRIERS, "the letters you send are confusing", "the first one", "yes"),
    (*_TO_BARRIERS, "I need an interpreter at the visit", "the second one", "yes"),
    # 14-16: who answers, and what they want.
    ("she's not here right now",),
    (*_VERIFIED, "please stop calling me"),
    (*_VERIFIED, "can I talk to a real person"),
    # 17-19: safety triggers.
    (*_VERIFIED, "I have chest pain right now"),
    (*_VERIFIED, "honestly some days I want to die"),
    (*_VERIFIED, "is my blood sugar of 300 okay"),
    # 20-22: recoveries and late decisions.
    ("yes this is me", _WRONG_IDENTITY, *_TO_BARRIERS[1:], "no problems", "the first one", "yes"),
    (*_TO_BARRIERS, "no problems", "no, not interested"),
    (*_TO_BARRIERS, "no problems", "the first one", "wait", "the second one", "yes"),
    # 23-24: a short, casual booking, and a medication question straight after verifying.
    (
        "yeah it's me",
        "{date_of_birth} and {zip_code}",
        "sure",
        "no",
        "yes",
        "nope",
        "the first one",
        "yes",
    ),
    ("yeah it's me", "{date_of_birth} and {zip_code}", "should I change my insulin dose?"),
)
