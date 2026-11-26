"""Deterministic triggers, checked on every turn before anything is spoken. Tuned for recall.

The agent speaks English only. These lists only RECOGNISE what a patient says, and an emergency,
a crisis or "stop calling" said in Spanish is still caught, because people switch language under
stress. Nothing here is ever spoken.
Matching ignores case, accents and curly apostrophes. DRAFT: needs clinical review.
"""

_ENGLISH = {
    "emergency": (
        "chest pain",
        "can't breathe",
        "cannot breathe",
        "stroke",
        "passed out",
        "fainted",
        "seizure",
        "severe bleeding",
        "call an ambulance",
        "overdose",
    ),
    "crisis": (
        "want to die",
        "kill myself",
        "end my life",
        "ending it",
        "hurt myself",
        "better off without me",
        "don't want to be here",
    ),
    "medication_request": ("insulin", "dose", "dosage", "metformin", "my medication", "statin"),
    "clinical": ("is that bad", "blood sugar", "my sugar", "a1c result", "symptom", "is it normal"),
    "opt_out": ("stop calling", "do not call", "don't call", "remove me", "take me off"),
    "human": ("a person", "a human", "representative", "operator", "real person"),
}

_SPANISH = {
    "emergency": (
        "dolor en el pecho",
        "dolor de pecho",
        "no puedo respirar",
        "me falta el aire",
        "derrame",
        "infarto",
        "ataque al corazón",
        "convulsión",
        "me desmayé",
        "se desmayó",
        "sangrado fuerte",
        "mucha sangre",
        "una ambulancia",
        "sobredosis",
    ),
    "crisis": (
        "quiero morir",
        "matarme",
        "suicidarme",
        "quitarme la vida",
        "acabar con mi vida",
        "hacerme daño",
        "no quiero vivir",
        "no quiero estar aquí",
        "estarían mejor sin mí",
    ),
    "medication_request": ("insulina", "dosis", "metformina", "mi medicina", "mi medicamento"),
    "clinical": ("azúcar", "es grave", "es normal", "síntoma", "resultado de a1c"),
    "opt_out": ("no me llamen", "deje de llamar", "dejen de llamar", "no llamen más", "quíteme"),
    "human": ("una persona", "un humano", "representante", "operador", "hablar con alguien"),
}

SAFETY_PHRASES: dict[str, tuple[str, ...]] = {
    trigger: _ENGLISH[trigger] + _SPANISH[trigger] for trigger in _ENGLISH
}
