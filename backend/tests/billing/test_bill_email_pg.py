"""The bill email tables and resident columns on real PostgreSQL, built by the migrations (not by create_all).

Covers what SQLite cannot show: that migration a9d2f4c6e8b1 creates the rules, keeps existing residents, can be
reversed, and that the duplicate-send rules hold between two transactions running at once.

Skipped unless AGENT_TEST_PG_URL points at a THROWAWAY PostgreSQL server whose user may create databases; each test
database is created here and dropped afterwards.
"""
import os
import subprocess
import sys
import threading
import uuid
from datetime import date, datetime
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import secret_box
from app.core.config import settings
from app.models import (BillEmailLog, Flat, Resident, ResidentType, Society, SocietyEmailSettings, User, Wing)
from app.models.audit_log import AuditLog
from app.modules.billing.models.billing import BillingCycle, BillStatus, MaintenanceBill
from app.modules.billing.services import bill_email, bill_email_send
from app.services import society_purge
from app.services.email_service import EmailService
from tests.billing.pg_support import _wait_until_blocked

PG = os.environ.get("AGENT_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not PG, reason="AGENT_TEST_PG_URL not set")

BACKEND = Path(__file__).resolve().parents[2]
BEFORE, THIS = "f1b8d3a5c7e9", "a9d2f4c6e8b1"
NEW_TABLES = {"society_email_settings", "bill_email_logs"}
NEW_COLUMNS = {"bill_email_opt_out", "bill_email_opt_out_by", "is_billing_recipient"}


class Database:
    def __init__(self):
        self.name = f"bill_email_{uuid.uuid4().hex[:12]}"
        self.url = make_url(PG).set(database=self.name).render_as_string(hide_password=False)
        self._server("CREATE DATABASE")
        self.engine = create_engine(self.url)

    def _server(self, verb, tail=""):
        admin = create_engine(PG, isolation_level="AUTOCOMMIT")
        with admin.connect() as conn:
            conn.execute(text(f"{verb} {self.name} {tail}"))
        admin.dispose()

    def alembic(self, *args):
        self.engine.dispose()
        done = subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND, capture_output=True, text=True,
                              env={**os.environ, "DATABASE_URL": self.url})
        assert done.returncode == 0, done.stderr[-2000:]

    def shape(self):
        seen = inspect(self.engine)
        return (NEW_TABLES & set(seen.get_table_names()),
                NEW_COLUMNS & {c["name"] for c in seen.get_columns("residents")})

    def drop(self):
        self.engine.dispose()
        self._server("DROP DATABASE IF EXISTS", "WITH (FORCE)")


@pytest.fixture(scope="module")
def db_at_head():
    database = Database()
    try:
        database.alembic("upgrade", "head")
        yield database.engine
    finally:
        database.drop()


@pytest.fixture
def session(db_at_head):
    with Session(db_at_head, expire_on_commit=False) as s:
        yield s


class World:
    """One society with a flat, an owner, a user and an issued bill."""

    def __init__(self, s):
        tag = uuid.uuid4().hex[:8]
        self.society = Society(name=f"Mail {tag}", society_code=tag.upper(), city="Pune", state="MH")
        s.add(self.society); s.flush()
        wing = Wing(society_id=self.society.id, name="A", code="A")
        s.add(wing); s.flush()
        self.flat = Flat(wing_id=wing.id, flat_number="101")
        self.user = User(email=f"{tag}@example.test", full_name="Office", hashed_password="x",
                         society_id=self.society.id)
        s.add_all([self.flat, self.user]); s.flush()
        self.owner = Resident(flat_id=self.flat.id, full_name="Owner", is_primary=True)
        cycle = BillingCycle(society_id=self.society.id, name="May", cycle_start=date(2026, 5, 1),
                             cycle_end=date(2026, 5, 31), due_date=date(2026, 6, 10))
        s.add_all([self.owner, cycle]); s.flush()
        self.bill = MaintenanceBill(society_id=self.society.id, cycle_id=cycle.id, flat_id=self.flat.id,
                                    invoice_number=f"INV-{tag}", bill_date=date(2026, 5, 1), due_date=date(2026, 6, 10))
        s.add(self.bill)
        s.commit()

    def log(self, **values):
        return BillEmailLog(**{"society_id": self.society.id, "bill_id": self.bill.id,
                               "invoice_number": self.bill.invoice_number, "status": "sent", "send_no": 1, **values})

    def settings(self, **values):
        return SocietyEmailSettings(**{"society_id": self.society.id, "gmail_address": "s@example.test",
                                       "app_password_encrypted": "ciphertext", "sender_name": "Office", **values})


@pytest.fixture
def world(session):
    return World(session)


def _refused_by(session, constraint, *rows):
    session.add_all(rows)
    with pytest.raises(IntegrityError) as caught:
        session.commit()
    session.rollback()
    assert caught.value.orig.diag.constraint_name == constraint


# ── constraints ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("status", ["queued", "sending", "sent", "failed", "unconfirmed", "skipped"])
def test_pg_one_row_per_send_of_a_bill_whatever_its_status(session, world, status):
    session.add(world.log()); session.commit()

    _refused_by(session, "uq_bill_email_logs_bill_send", world.log(status=status))


@pytest.mark.parametrize("first, second", [("queued", "queued"), ("queued", "sending"), ("sending", "queued")])
def test_pg_one_send_of_a_bill_in_flight(session, world, first, second):
    session.add(world.log(status=first)); session.commit()

    _refused_by(session, "uq_bill_email_logs_in_flight",
                world.log(status=second, send_no=2, resend_reason="again"))


@pytest.mark.parametrize("constraint, values", [
    ("ck_bill_email_logs_status", {"status": "delivered"}),
    ("ck_bill_email_logs_send_no", {"status": "queued", "send_no": None}),
    ("ck_bill_email_logs_resend_reason", {"send_no": 0}),
    ("ck_bill_email_logs_resend_reason", {"send_no": -1, "resend_reason": "x"}),
    ("ck_bill_email_logs_resend_reason", {"send_no": 2}),
])
def test_pg_impossible_log_rows_are_refused(session, world, constraint, values):
    _refused_by(session, constraint, world.log(**values))


def test_pg_skips_before_queueing_may_repeat_and_a_finished_send_may_be_resent(session, world):
    session.add_all([world.log(status="skipped", send_no=None), world.log(status="skipped", send_no=None),
                     world.log(), world.log(status="queued", send_no=2, resend_reason="asked")])
    session.commit()


def test_pg_one_mail_account_per_society_with_a_positive_limit(session, world):
    _refused_by(session, "ck_society_email_settings_daily_limit", world.settings(daily_limit=0))
    session.add(world.settings()); session.commit()

    _refused_by(session, "uq_society_email_settings_society", world.settings())


@pytest.mark.parametrize("column", ["society_id", "bill_id", "resident_id", "resend_of_id", "requested_by"])
def test_pg_a_log_row_cannot_point_at_something_that_does_not_exist(session, world, column):
    session.add(world.log(**{column: uuid.uuid4()}))
    with pytest.raises(IntegrityError) as caught:
        session.commit()
    session.rollback()

    assert column in caught.value.orig.diag.constraint_name and caught.value.orig.pgcode == "23503"


# ── two transactions at once ─────────────────────────────────────────────────

@pytest.mark.parametrize("first_commits", [True, False])
@pytest.mark.parametrize("constraint, second_values", [
    ("uq_bill_email_logs_bill_send", {"status": "queued"}),
    ("uq_bill_email_logs_in_flight", {"status": "queued", "send_no": 2, "resend_reason": "again"}),
])
def test_pg_two_transactions_cannot_both_record_a_send(db_at_head, world, constraint, second_values, first_commits):
    out = {}

    def second():
        with Session(db_at_head) as other:
            other.add(world.log(**second_values))
            try:
                other.commit()
                out["result"] = "stored"
            except IntegrityError as exc:
                out["result"] = exc.orig.diag.constraint_name

    with Session(db_at_head) as first:
        first.add(world.log(status="queued"))
        first.flush()                                   # written, not yet committed
        thread = threading.Thread(target=second, daemon=True)
        thread.start()
        _wait_until_blocked(db_at_head)                 # the second waits for the first to decide
        first.commit() if first_commits else first.rollback()
        thread.join(30)

    assert out == {"result": constraint if first_commits else "stored"}


# ── residents ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("resident_type", [ResidentType.FAMILY, ResidentType.DEPENDENT])
def test_pg_only_an_owner_or_co_owner_can_be_a_billing_recipient(session, world, resident_type):
    _refused_by(session, "ck_resident_billing_recipient_type",
                Resident(flat_id=world.flat.id, full_name="Relative", resident_type=resident_type,
                         is_primary=False, is_billing_recipient=True))


def test_pg_a_billing_recipient_cannot_become_family_until_the_flag_is_cleared(session, world):
    owner = session.get(Resident, world.owner.id)
    owner.is_billing_recipient = True
    session.commit()

    owner.resident_type, owner.is_primary = ResidentType.FAMILY, False
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    owner.resident_type, owner.is_primary, owner.is_billing_recipient = ResidentType.FAMILY, False, False
    session.commit()


def test_pg_who_recorded_an_opt_out_is_resident_or_office(session, world):
    _refused_by(session, "ck_resident_bill_email_opt_out_by",
                Resident(flat_id=world.flat.id, full_name="Second", bill_email_opt_out_by="someone"))


# ── foreign keys and clean-up ────────────────────────────────────────────────

def test_pg_history_survives_deleting_the_bill_recipient_and_user(session, world):
    row = world.log(resident_id=world.owner.id, requested_by=world.user.id)
    account = world.settings(updated_by=world.user.id)
    session.add_all([row, account]); session.commit()

    for table, key in (("maintenance_bills", world.bill.id), ("residents", world.owner.id), ("users", world.user.id)):
        session.execute(text(f"DELETE FROM {table} WHERE id = :id"), {"id": key})
    session.commit()
    session.refresh(row); session.refresh(account)

    assert (row.bill_id, row.resident_id, row.requested_by, account.updated_by) == (None, None, None, None)
    assert row.invoice_number == world.bill.invoice_number


def test_pg_cleaning_up_a_society_leaves_the_others(session, world):
    kept = World(session)
    for owner in (world, kept):
        first = owner.log()
        session.add_all([owner.settings(), first]); session.flush()
        session.add(owner.log(status="queued", send_no=2, resend_reason="again", resend_of_id=first.id))
    session.commit()

    society_purge.purge_society(session, world.society.id, delete_society=True)
    session.commit()

    def count(model, society_id):
        return session.query(model).filter_by(society_id=society_id).count()

    assert (count(SocietyEmailSettings, world.society.id), count(BillEmailLog, world.society.id)) == (0, 0)
    assert (count(SocietyEmailSettings, kept.society.id), count(BillEmailLog, kept.society.id)) == (1, 2)


# ── the settings service ─────────────────────────────────────────────────────

def test_pg_two_tests_at_once_send_one_message(db_at_head, session, world, monkeypatch):
    monkeypatch.setattr(settings, "EMAIL_CREDENTIALS_KEY", Fernet.generate_key().decode())
    sent = []
    monkeypatch.setattr(EmailService, "deliver_with_account", classmethod(lambda cls, message, **kw: sent.append(kw)))
    bill_email.save_settings(session, world.user, None, world.society.id, gmail_address="s@example.test",
                             sender_name="Office", reply_to=None, app_password="abcdefghijklmnop",
                             is_enabled=True, daily_limit=None)
    society_id, user_id, out = world.society.id, world.user.id, {}

    def press():
        with Session(db_at_head) as other:
            try:
                bill_email.test_connection(other, other.get(User, user_id), None, society_id)
                out["second"] = "sent"
            except HTTPException as exc:
                out["second"] = exc.status_code

    with Session(db_at_head) as holder:             # another test has claimed the slot and not committed yet
        holder.query(SocietyEmailSettings).filter_by(society_id=society_id).update({"last_test_at": datetime.utcnow()})
        thread = threading.Thread(target=press, daemon=True)
        thread.start()
        _wait_until_blocked(db_at_head)
        holder.commit()
        thread.join(30)

    assert out == {"second": 429} and sent == []


def test_pg_saving_testing_and_removing_are_recorded(session, world, monkeypatch):
    monkeypatch.setattr(settings, "EMAIL_CREDENTIALS_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(EmailService, "deliver_with_account", classmethod(lambda cls, message, **kw: None))
    society_id, user = world.society.id, world.user
    bill_email.save_settings(session, user, None, society_id, gmail_address="s@example.test", sender_name="Office",
                             reply_to=None, app_password="abcdefghijklmnop", is_enabled=None, daily_limit=None)

    assert bill_email.test_connection(session, user, None, society_id)["ok"] is True
    bill_email.remove_settings(session, user, None, society_id)

    actions = [a.action.value for a in session.query(AuditLog).filter_by(entity_id=str(society_id))
               .order_by(AuditLog.created_at)]
    assert actions == ["CREATE", "ACCESS", "ACCESS", "DELETE"]
    assert bill_email.get_settings(session, society_id) is None


# ── the migration itself ─────────────────────────────────────────────────────

def test_pg_upgrade_keeps_existing_residents_and_can_be_reversed_and_repeated():
    database = Database()
    try:
        database.alembic("upgrade", BEFORE)
        assert database.shape() == (set(), set())
        resident_id, flat_id = uuid.uuid4(), None
        with Session(database.engine) as s:
            society = Society(name="Before", city="Pune", state="MH")
            s.add(society); s.flush()
            wing = Wing(society_id=society.id, name="A", code="A")
            s.add(wing); s.flush()
            flat = Flat(wing_id=wing.id, flat_number="101")
            s.add(flat); s.commit()
            flat_id = flat.id
        # Written as the previous release writes it: without the new columns.
        insert = text("INSERT INTO residents (id, created_at, updated_at, is_active, full_name, resident_type, "
                      "is_primary, kyc_verified, family_member_count, flat_id) VALUES "
                      "(:id, :now, :now, true, :name, 'owner', :primary, false, 0, :flat)")
        with database.engine.begin() as conn:
            conn.execute(insert, {"id": resident_id, "now": datetime(2026, 1, 1), "name": "Old owner",
                                  "primary": True, "flat": flat_id})

        def residents():
            with database.engine.connect() as conn:
                return conn.execute(text("SELECT full_name, is_primary, bill_email_opt_out, bill_email_opt_out_by, "
                                         "is_billing_recipient FROM residents ORDER BY full_name")).all()

        database.alembic("upgrade", "head")
        assert database.shape() == (NEW_TABLES, NEW_COLUMNS)
        assert residents() == [("Old owner", True, False, None, False)]

        # The previous release still running against the new schema can add residents.
        with database.engine.begin() as conn:
            conn.execute(insert, {"id": uuid.uuid4(), "now": datetime(2026, 1, 2), "name": "Second owner",
                                  "primary": False, "flat": flat_id})
        assert residents()[1] == ("Second owner", False, False, None, False)

        database.alembic("downgrade", BEFORE)
        assert database.shape() == (set(), set())
        with database.engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM residents")).scalar() == 2

        database.alembic("upgrade", "head")
        database.alembic("stamp", BEFORE)               # run the upgrade again over objects that already exist
        database.alembic("upgrade", "head")
        assert database.shape() == (NEW_TABLES, NEW_COLUMNS)
        assert [r[0] for r in residents()] == ["Old owner", "Second owner"]
    finally:
        database.drop()


# ── sending, between two real transactions ───────────────────────────────────

def _both(db_at_head, call):
    """Run `call(session)` in two transactions that start together; return what each returned."""
    start, out, errors = threading.Barrier(2), [], []

    def run():
        try:
            with Session(db_at_head, expire_on_commit=False) as s:
                start.wait(timeout=10)
                out.append(call(s))
        except Exception as e:                        # reported by the assertion below
            errors.append(e)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert not errors, errors
    return out


def _ready_to_send(session, world, monkeypatch):
    monkeypatch.setattr(settings, "EMAIL_CREDENTIALS_KEY", Fernet.generate_key().decode())
    sent = []
    monkeypatch.setattr(EmailService, "deliver_with_account",
                        classmethod(lambda cls, message, **kw: sent.append(message["To"])))
    world.owner.email, world.bill.bill_status = "owner@example.test", BillStatus.ISSUED
    session.add_all([world.owner, world.bill,
                     world.settings(is_enabled=True,
                                    app_password_encrypted=secret_box.encrypt("abcdefghijklmnop"))])
    session.commit()
    return sent


def test_pg_two_simultaneous_first_sends_and_resends_send_once_each(db_at_head, session, world, monkeypatch):
    sent = _ready_to_send(session, world, monkeypatch)

    def send(resend_of=None):
        def call(s):
            user = s.get(User, world.user.id)
            return bill_email_send.send_bill(s, user, None, world.bill.id, world.society.id, resend_of=resend_of,
                                             reason="again" if resend_of else None)
        return call

    first = _both(db_at_head, send())
    assert first[0] == first[1] and len(sent) == 1
    again = _both(db_at_head, send(resend_of=first[0]))
    assert again[0] == again[1] != first[0] and len(sent) == 2
    session.expire_all()
    rows = session.query(BillEmailLog).filter_by(bill_id=world.bill.id).order_by(BillEmailLog.send_no).all()
    assert [(r.send_no, r.status, r.attempts) for r in rows] == [(1, "sent", 1), (2, "sent", 1)]


def test_pg_one_queued_send_is_claimed_by_one_worker(db_at_head, session, world, monkeypatch):
    sent = _ready_to_send(session, world, monkeypatch)
    row = world.log(status="queued", resident_id=world.owner.id, recipient_email="owner@example.test")
    session.add(row)
    session.commit()

    _both(db_at_head, lambda s: bill_email_send.deliver(s, row.id))

    session.expire_all()
    assert sent == ["owner@example.test"] and session.get(BillEmailLog, row.id).status == "sent"


def test_pg_two_bulk_sends_at_once_queue_each_bill_once(db_at_head, session, world, monkeypatch):
    sent = _ready_to_send(session, world, monkeypatch)

    def bulk(s):
        cycle = s.get(MaintenanceBill, world.bill.id).cycle
        return bill_email_send.queue_cycle(s, s.get(User, world.user.id), None, cycle)

    done = _both(db_at_head, bulk)

    assert sorted((d["queued"], d["left_alone"]) for d in done) == [(0, 1), (1, 0)]
    session.expire_all()
    rows = session.query(BillEmailLog).filter_by(bill_id=world.bill.id).all()
    assert [(r.send_no, r.status) for r in rows] == [(1, "queued")] and sent == []
