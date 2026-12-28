"""The tables behind emailing bills: what the database itself refuses, and what a society clean-up removes.

The rules matter because they are the last guard against sending a bill twice or emailing for the wrong person.
"""
import uuid
from datetime import date

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import BillEmailLog, Resident, ResidentType, SocietyEmailSettings
from app.modules.billing.models.billing import BillingCycle, MaintenanceBill
from app.services import society_purge
from tests.conftest import make_flat, make_society, make_wing


def _flat(db, name="Mail Society"):
    society = make_society(db, name)
    return society, make_flat(db, make_wing(db, society.id).id)


def _bill(db, society, flat, number="INV-1"):
    cycle = BillingCycle(society_id=society.id, name="May 2026", cycle_start=date(2026, 5, 1),
                         cycle_end=date(2026, 5, 31), due_date=date(2026, 6, 10))
    db.add(cycle); db.flush()
    bill = MaintenanceBill(society_id=society.id, cycle_id=cycle.id, flat_id=flat.id, invoice_number=number,
                           bill_date=date(2026, 5, 1), due_date=date(2026, 6, 10))
    db.add(bill); db.commit()
    return bill


def _log(society, bill, **values):
    values = {"status": "sent", "send_no": 1, **values}
    return BillEmailLog(society_id=society.id, bill_id=bill.id, invoice_number=bill.invoice_number, **values)


def _refused(db, row):
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.add(row)
            db.flush()


def _settings(society, **values):
    values = {"gmail_address": "society@example.test", "app_password_encrypted": "ciphertext",
              "sender_name": "Society office", **values}
    return SocietyEmailSettings(society_id=society.id, **values)


def test_settings_start_switched_off_with_a_daily_limit(db):
    society, _ = _flat(db)
    db.add(_settings(society)); db.commit()

    row = db.query(SocietyEmailSettings).filter_by(society_id=society.id).one()
    assert row.is_enabled is False and row.daily_limit == 400


def test_one_mail_account_per_society_and_a_positive_limit(db):
    society, _ = _flat(db)
    other, _ = _flat(db, "Other Society")
    db.add(_settings(society)); db.commit()

    _refused(db, _settings(society, gmail_address="second@example.test"))
    _refused(db, _settings(other, daily_limit=0))


def test_the_same_send_of_a_bill_cannot_be_recorded_twice(db):
    society, flat = _flat(db)
    bill = _bill(db, society, flat)
    db.add(_log(society, bill)); db.commit()

    for status in ("queued", "sent", "failed", "unconfirmed", "skipped"):
        _refused(db, _log(society, bill, status=status))


def test_only_one_send_of_a_bill_is_in_flight(db):
    society, flat = _flat(db)
    bill = _bill(db, society, flat)
    db.add(_log(society, bill, status="queued")); db.commit()

    _refused(db, _log(society, bill, status="sending", send_no=2, resend_reason="asked again"))


def test_a_resend_needs_a_reason_and_is_allowed_once_the_earlier_send_is_over(db):
    society, flat = _flat(db)
    bill = _bill(db, society, flat)
    db.add(_log(society, bill)); db.commit()

    _refused(db, _log(society, bill, status="queued", send_no=2))
    db.add(_log(society, bill, status="queued", send_no=2, resend_reason="resident did not receive it"))
    db.commit()


@pytest.mark.parametrize("values", [
    {"status": "delivered"},
    {"status": "queued", "send_no": None},
    {"status": "sent", "send_no": None},
    {"status": "sent", "send_no": 0},
])
def test_impossible_log_rows_are_refused(db, values):
    society, flat = _flat(db)
    _refused(db, _log(society, _bill(db, society, flat), **values))


def test_skips_before_queueing_may_repeat(db):
    society, flat = _flat(db)
    bill = _bill(db, society, flat)

    db.add_all([_log(society, bill, status="skipped", send_no=None, skip_reason="no_primary_owner") for _ in range(2)])
    db.commit()


def test_history_survives_deleting_the_bill_and_the_recipient(db):
    society, flat = _flat(db)
    bill = _bill(db, society, flat)
    owner = Resident(flat_id=flat.id, full_name="Owner")
    db.add(owner); db.flush()
    row = _log(society, bill, resident_id=owner.id)
    db.add(row); db.commit()

    db.delete(bill); db.delete(owner); db.commit()
    db.refresh(row)

    assert row.bill_id is None and row.resident_id is None and row.invoice_number == "INV-1"


def test_residents_start_opted_in_and_not_a_billing_recipient(db):
    _, flat = _flat(db)
    resident = Resident(flat_id=flat.id, full_name="Owner")
    db.add(resident); db.commit()

    assert resident.bill_email_opt_out is False and resident.is_billing_recipient is False
    assert resident.bill_email_opt_out_by is None


@pytest.mark.parametrize("resident_type", [ResidentType.FAMILY, ResidentType.DEPENDENT])
def test_only_an_owner_or_co_owner_can_be_a_billing_recipient(db, resident_type):
    _, flat = _flat(db)
    _refused(db, Resident(flat_id=flat.id, full_name="Relative", resident_type=resident_type, is_primary=False,
                          is_billing_recipient=True))
    db.add(Resident(flat_id=flat.id, full_name="Second owner", resident_type=ResidentType.CO_OWNER,
                    is_primary=False, is_billing_recipient=True))
    db.commit()


def test_who_recorded_an_opt_out_is_resident_or_office(db):
    _, flat = _flat(db)
    _refused(db, Resident(flat_id=flat.id, full_name="Owner", bill_email_opt_out_by="someone"))


def test_cleaning_up_a_society_removes_its_mail_account_and_history_only(db):
    society, flat = _flat(db)
    other, other_flat = _flat(db, "Kept Society")
    for owner, its_flat in ((society, flat), (other, other_flat)):
        bill = _bill(db, owner, its_flat, number=f"INV-{uuid.uuid4().hex[:6]}")
        first = _log(owner, bill)
        db.add_all([_settings(owner), first]); db.flush()
        db.add(_log(owner, bill, status="queued", send_no=2, resend_reason="again", resend_of_id=first.id))
    db.commit()

    society_purge.purge_society(db, society.id)
    db.commit()

    assert db.query(SocietyEmailSettings).filter_by(society_id=society.id).count() == 0
    assert db.query(BillEmailLog).filter_by(society_id=society.id).count() == 0
    assert db.query(SocietyEmailSettings).filter_by(society_id=other.id).count() == 1
    assert db.query(BillEmailLog).filter_by(society_id=other.id).count() == 2
