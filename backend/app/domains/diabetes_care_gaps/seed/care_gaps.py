"""Care-gap codes for this pack: the four the use case names, in its own words."""

CARE_GAP_TYPES = {
    "A1c": "HbA1c test",
    "Eye": "Retinal examination",
    "KED": "Kidney screening",
    "PCP": "Primary-care follow-up",
}

# One hospital, Northside Primary Care, runs every care gap side by side: each care gap has its
# own slots (the lab draws an HbA1c at 10:00 while the eye clinic examines someone else at
# 10:00). A slot belongs to one service, and only that care gap can be booked into it.
SERVICES = {
    "hba1c_lab": "HbA1c test",
    "eye_exam": "Retinal examination",
    "kidney_lab": "Kidney screening",
    "primary_care": "Primary-care follow-up",
}

# Which service (slots) closes each care gap: one each.
CARE_GAP_SERVICES = {
    "A1c": "hba1c_lab",
    "Eye": "eye_exam",
    "KED": "kidney_lab",
    "PCP": "primary_care",
}
