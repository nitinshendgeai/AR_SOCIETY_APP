"""Emailing a whole cycle or wing: what would go, the queue and its sender, the daily limit and automatic retry.
No mail is sent: the delivery call is replaced."""
from datetime import date, datetime, timedelta

import pytest

from app.models import BillEmailLog, Resident, ResidentType, SocietyEmailSettings
from app.models.wing import Wing
from app.modules.billing.models.billing import BillStatus, MaintenanceBill
from app.modules.billing.services import bill_email_queue as queue
from app.modules.billing.services import bill_email_send as sending
from app.services.email_service import AccountDeliveryError, EmailService
from tests.billing.test_bill_email_send import World, _login, gmail, key  # noqa: F401 — fixtures
from tests.conftest import make_flat


@pytest.fixture(autouse=True)
def no_pacing(monkeypatch):
    monkeypatch.setattr(queue, "PACE_SECONDS", 0)
    queue._last_sent.clear()


class Cycle(World):
    """World's one flat and bill, with more added: each flat has a primary owner unless `email` says otherwise."""

    def __init__(self, db, name="Green Park"):
        super().__init__(db, name)
        self.owner()
        self.wing_id = self.flat.wing_id
        self.cycle_id = self.bill.cycle_id

    def add(self, number, email=None, status=BillStatus.ISSUED, wing_id=None):
        flat = make_flat(self.db, wing_id or self.wing_id, flat_number=number)
        self.db.add(Resident(flat_id=flat.id, full_name=f"Owner {number}", is_primary=True,
                             resident_type=ResidentType.OWNER,
                             email=f"owner{number}@example.test" if email is None else email or None))
        bill = MaintenanceBill(society_id=self.society.id, cycle_id=self.cycle_id, flat_id=flat.id,
                               invoice_number=f"INV-{number}", bill_status=status, bill_date=date(2026, 5, 1),
                               due_date=date(2026, 6, 10))
        self.db.add(bill); self.db.commit()
        return bill

    def url(self, tail):
        return f"/api/v1/billing/cycles/{self.cycle_id}/{tail}"

    def preview(self, client, **params):
        return client.get(self.url("email-preview"), params=params, headers=self.manager["headers"])

    def bulk(self, client, tail="email", **body):
        return client.post(self.url(tail), json=body, headers=self.manager["headers"])

    def statuses(self):
        self.db.expire_all()
        return {r.invoice_number: r.status
                for r in self.db.query(BillEmailLog).filter_by(society_id=self.society.id)}

    def drain(self):
        while queue.run_pass(self.db):
            pass


@pytest.fixture
def cycle(db):
    return Cycle(db)


def test_preview_counts_and_bulk_queues_only_unsent_unpaid_bills_then_sends_each_once(client, cycle, gmail):
    cycle.add("201")
    cycle.add("202", email="")                                   # nobody to send to
    cycle.add("203", status=BillStatus.PAID)                     # paid: one at a time only
    cycle.add("204", status=BillStatus.GENERATED)                # not issued

    before = cycle.preview(client).json()
    assert (before["to_send"], before["over_limit"], before["enabled"]) == (2, 0, True)
    assert [(s["invoice_number"], s["reason"]) for s in before["skipped"]] == [("INV-202", "no_email_no_alternate")]
    assert cycle.statuses() == {}                                # a preview writes nothing

    done = cycle.bulk(client).json()
    assert (done["queued"], done["skipped"], done["left_alone"]) == (2, 1, 0)
    assert gmail.sent == []                                      # the request only queues
    cycle.drain()
    assert sorted(cycle.statuses().values()) == ["sent", "sent", "skipped"] and len(gmail.sent) == 2

    again = cycle.bulk(client).json()                            # nothing sent twice, the skip row is reused
    assert (again["queued"], again["skipped"], again["left_alone"]) == (0, 1, 2)
    cycle.drain()
    assert len(gmail.sent) == 2 and len(cycle.statuses()) == 3


def test_a_skipped_bill_is_sent_on_the_same_row_once_it_has_an_address(client, db, cycle, gmail):
    cycle.add("202", email="")
    cycle.bulk(client)
    db.query(Resident).filter_by(full_name="Owner 202").update({"email": "late@example.test"})
    db.commit()

    assert cycle.bulk(client).json()["queued"] == 1
    cycle.drain()

    assert cycle.statuses()["INV-202"] == "sent"
    assert db.query(BillEmailLog).filter_by(invoice_number="INV-202").count() == 1


def test_one_wing_only(client, db, cycle, gmail):
    other = Wing(society_id=cycle.society.id, name="B Wing", code="B")
    db.add(other); db.commit()
    cycle.add("301", wing_id=other.id)

    assert cycle.preview(client, wing_id=str(other.id)).json()["to_send"] == 1
    assert cycle.bulk(client, wing_id=str(other.id)).json()["queued"] == 1
    cycle.drain()

    assert [m["To"] for m, _ in gmail.sent] == ["owner301@example.test"]


def test_the_daily_limit_holds_the_rest_back_for_a_single_send_too(client, db, cycle, gmail):
    cycle.add("201"); cycle.add("202")
    db.query(SocietyEmailSettings).update({"daily_limit": 1}); db.commit()

    assert cycle.preview(client).json()["over_limit"] == 2
    cycle.bulk(client)
    cycle.drain()

    assert sorted(cycle.statuses().values()) == ["queued", "queued", "sent"] and len(gmail.sent) == 1
    db.query(BillEmailLog).filter_by(status="sent").update({"sent_at": datetime.utcnow() - timedelta(hours=25)})
    db.query(BillEmailLog).filter_by(status="queued").update({"next_attempt_at": None}); db.commit()
    cycle.drain()
    assert len(gmail.sent) == 2                                  # one more in the next day


@pytest.mark.parametrize("error", [
    AccountDeliveryError("connect", "x"),
    AccountDeliveryError("send", "x", refused=True, code=451),
])
def test_a_temporary_failure_is_retried_three_times_with_back_off(client, db, cycle, gmail, error):
    cycle.bulk(client)
    gmail.fail = error
    for attempt in (1, 2, 3):
        cycle.drain()
        row = db.query(BillEmailLog).one()
        assert (row.status, row.attempts) == ("queued", attempt) and row.next_attempt_at > datetime.utcnow()
        row.next_attempt_at = None; db.commit()
    cycle.drain()

    assert cycle.statuses() == {cycle.bill.invoice_number: "failed"}


@pytest.mark.parametrize("error,status", [
    (AccountDeliveryError("send", "x", refused=True, code=550), "failed"),     # a bad recipient
    (AccountDeliveryError("tls", "x"), "failed"),
    (AccountDeliveryError("send", "x"), "unconfirmed"),                        # it may have left
])
def test_other_failures_are_not_retried_by_themselves(client, db, cycle, gmail, error, status):
    cycle.bulk(client)
    gmail.fail = error
    cycle.drain()

    row = db.query(BillEmailLog).one()
    assert (row.status, row.attempts) == (status, 1)


def test_the_daily_quota_defers_the_societys_whole_queue(client, db, cycle, gmail):
    cycle.add("201")
    cycle.bulk(client)
    gmail.fail = AccountDeliveryError("send", "x", refused=True, code=550, quota=True)
    cycle.drain()

    rows = db.query(BillEmailLog).all()
    assert [r.status for r in rows] == ["queued", "queued"]
    assert all(r.next_attempt_at > datetime.utcnow() + timedelta(hours=23) for r in rows)


def test_a_wrong_password_pauses_the_queue_until_somebody_asks_again(client, db, cycle, gmail):
    cycle.add("201"); cycle.add("202")
    cycle.bulk(client)
    gmail.fail = AccountDeliveryError("login", "x")
    cycle.drain()

    assert sorted(cycle.statuses().values()) == ["failed", "queued", "queued"]
    other = Cycle(db, "Other")                                   # another society's queue still runs
    gmail.fail = None
    other.bulk(client)
    other.drain()
    assert list(other.statuses().values()) == ["sent"] and sorted(cycle.statuses().values())[0] == "failed"
    assert len(gmail.sent) == 1

    retried = cycle.bulk(client, "email/retry-failed").json()
    cycle.drain()
    assert retried["queued"] == 1 and set(cycle.statuses().values()) == {"sent"}


def test_retry_failed_leaves_unconfirmed_sends_alone(client, db, cycle, gmail):
    cycle.bulk(client)
    gmail.fail = AccountDeliveryError("send", "x")
    cycle.drain()

    assert cycle.bulk(client, "email/retry-failed").json()["queued"] == 0
    assert cycle.preview(client).json()["unconfirmed"] == 1


def test_bulk_needs_the_office_of_that_society_and_email_turned_on(client, db, cycle, gmail):
    stranger = Cycle(db, "Other").manager
    resident = _login(db, cycle.society, "Resident")
    for who, expected in ((stranger, 404), (resident, 403)):
        assert client.get(cycle.url("email-preview"), headers=who["headers"]).status_code == expected
        for tail in ("email", "email/retry-failed"):
            assert client.post(cycle.url(tail), headers=who["headers"]).status_code == expected

    db.query(SocietyEmailSettings).filter_by(society_id=cycle.society.id).update({"is_enabled": False})
    db.commit()
    assert cycle.bulk(client).status_code == 409 and cycle.statuses() == {}


def test_a_single_send_is_left_to_the_sender_when_it_is_running(client, cycle, gmail, monkeypatch):
    monkeypatch.setattr(queue, "_started", True)

    body = cycle.send(client).json()
    assert body["status"] == "queued" and gmail.sent == []
    cycle.drain()

    assert cycle.statuses() == {cycle.bill.invoice_number: "sent"}


def test_the_gmail_reply_code_and_quota_are_read():
    import smtplib
    assert EmailService._reply(smtplib.SMTPDataError(550, b"5.4.5 Daily user sending limit exceeded")) == (550, True)
    assert EmailService._reply(smtplib.SMTPRecipientsRefused({"a@b.test": (451, b"try later")})) == (451, False)
    assert EmailService._reply(OSError()) == (None, False)
