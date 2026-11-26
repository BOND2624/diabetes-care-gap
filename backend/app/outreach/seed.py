"""Loads the pack's synthetic data and the first Admin: python -m app.outreach.seed"""

import sys
from argparse import ArgumentParser

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

import app.outreach.models  # noqa: F401  (registers the tables)
from app.access.models import AppUser
from app.access.users import create_user, reset_password
from app.core.config import get_settings
from app.core.database import get_engine
from app.outreach.enums import AppRole
from app.outreach.models import (
    AppointmentSlot,
    CallOutcomeCode,
    CareGapType,
    Patient,
    PatientCareGap,
)
from app.outreach.outcome_catalog import OUTCOME_CODES
from app.outreach.pack import DomainPack, load_pack


def seed_lookups(db: Session, pack: DomainPack) -> None:
    for code, label in pack.care_gap_types.items():
        if db.get(CareGapType, code) is None:
            db.add(
                CareGapType(care_gap_code=code, label=label, service=pack.care_gap_services[code])
            )
    for code, category, label in OUTCOME_CODES:
        if db.get(CallOutcomeCode, code) is None:
            db.add(CallOutcomeCode(outcome_code=code, category=category, label=label))
    db.flush()


def seed_patients(db: Session, pack: DomainPack) -> int:
    if db.scalar(select(Patient.patient_id).limit(1)) is not None:
        return 0
    records = pack.synthetic_patients()
    for record in records:
        gaps = record.pop("care_gaps")
        db.add(Patient(**record))
        db.flush()
        for code, due_date in gaps:
            db.add(
                PatientCareGap(
                    patient_id=record["patient_id"], care_gap_code=code, due_date=due_date
                )
            )
    return len(records)


def seed_slots(db: Session, pack: DomainPack) -> int:
    if db.scalar(select(AppointmentSlot.slot_id).limit(1)) is not None:
        return 0
    slots = pack.synthetic_slots()
    db.add_all(AppointmentSlot(**slot) for slot in slots)
    return len(slots)


def seed_first_admin(db: Session) -> str | None:
    """Returns the generated password, or None when users already exist."""
    if db.scalar(select(AppUser.user_id).limit(1)) is not None:
        return None
    _, password = create_user(
        db, None, get_settings().seed_admin_email, "First Admin", AppRole.ADMIN
    )
    return password


def reset_first_admin_password(db: Session) -> str:
    """The way back in when the first Admin is locked out or their password has expired."""
    email = get_settings().seed_admin_email
    admin = db.scalar(select(AppUser).where(AppUser.email == email))
    if admin is None:
        raise SystemExit(f"No user with the email {email}")
    _, password = reset_password(db, None, admin.user_id)
    return password


def show_admin_password(password: str) -> None:
    print(f"First Admin: {get_settings().seed_admin_email}")
    print(f"Temporary password (shown once): {password}")


def clean(confirmed: bool = False) -> None:
    """--clean: campaigns, calls, worklist and appointments go; patients, slots, users and
    settings stay. Asks first, unless --yes (it cannot be undone)."""
    from app.outreach.clean import clean_campaign_data

    if not confirmed:
        if not sys.stdin.isatty():
            print("Refusing to clean without confirmation: add --yes to run it non-interactively.")
            raise SystemExit(1)
        answer = input(
            "This permanently removes every campaign, call, worklist item and appointment.\n"
            "Patients, appointment slots, users and settings are kept. Continue? [y/N] "
        )
        if answer.strip().lower() not in ("y", "yes"):
            print("Nothing was changed.")
            return
    with sessionmaker(bind=get_engine())() as db:
        counts = clean_campaign_data(db)
        db.commit()
    print("Removed:")
    for name, count in counts.items():
        if name not in ("slots_freed", "care_gaps_reopened"):
            print(f"  {name}: {count}")
    print(f"Slots made free again: {counts['slots_freed']}")
    print(f"Care gaps reopened: {counts['care_gaps_reopened']}")
    print("Kept: patients, appointment slots, users and settings.")


def main() -> None:
    parser = ArgumentParser(description="Load dummy data and create the first Admin.")
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Also load demo users, campaigns in every status and a few weeks of calls",
    )
    parser.add_argument(
        "--reset-admin-password",
        action="store_true",
        help="Only give the first Admin a new temporary password",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Remove campaigns, calls, the worklist and appointments; keep patients, slots (all "
        "made free again), users and settings",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="With --clean: do not ask for confirmation",
    )
    parser.add_argument(
        "--sample-worklist",
        action="store_true",
        help="Only add open sample callbacks and follow-ups for patients in running campaigns",
    )
    args = parser.parse_args()
    if args.clean:
        clean(confirmed=args.yes)
        return
    if args.sample_worklist:
        from app.conversation.demo_seed import add_sample_worklist

        with sessionmaker(bind=get_engine())() as db:
            added = add_sample_worklist(db)
            db.commit()
        print(f"Added {added['callbacks']} callbacks and {added['follow_ups']} follow-ups")
        return
    if args.reset_admin_password:
        with sessionmaker(bind=get_engine())() as db:
            password = reset_first_admin_password(db)
            db.commit()
        show_admin_password(password)
        return

    pack = load_pack()
    with sessionmaker(bind=get_engine())() as db:
        admin_password = seed_first_admin(db)
        seed_lookups(db, pack)
        patients = seed_patients(db, pack)
        slots = seed_slots(db, pack)
        db.commit()
        demo = _seed_demo(db, pack) if args.demo else None
    print(f"Seeded {patients} patients and {slots} slots")
    if admin_password is not None:
        show_admin_password(admin_password)
    if demo is not None:
        print(demo)


def _seed_demo(db: Session, pack: DomainPack) -> str:
    # Imported here: the demo runs calls through app.conversation, which imports this package.
    from app.conversation.demo_seed import describe, seed_demo

    admin = db.scalar(select(AppUser).where(AppUser.email == get_settings().seed_admin_email))
    if admin is None:
        return "Demo data skipped: the first Admin does not exist"
    summary = seed_demo(db, pack, admin.user_id)
    db.commit()
    if summary is None:
        return "Demo data skipped: campaigns already exist"
    lines = ["Demo campaigns:"]
    lines += [f"  {name}: {status}" for name, status in summary.campaigns.items()]
    lines.append(f"Calls placed: {summary.calls}")
    lines += [f"  {table}: {count}" for table, count in describe(db).items()]
    if summary.passwords:
        lines.append("Demo users (temporary passwords, shown once, valid 24 hours):")
        lines += [f"  {email}: {password}" for email, password in summary.passwords.items()]
    return "\n".join(lines)


if __name__ == "__main__":
    main()
