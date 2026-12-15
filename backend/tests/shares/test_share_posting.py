"""Share money posts to the books by itself (design: docs/audit/ACCOUNTS_AGENT_AUTOPOSTING_DESIGN.md §3.2)."""
from datetime import date
from decimal import Decimal as D

from app.modules.accounts.models.accounts import Voucher
from app.modules.accounts.services.accounts_service import AccountsService
from tests.conftest import make_flat, make_society, make_user, make_wing

S = "/api/v1/shares"
LONG_AGO = "2015-04-01"


def _rig(db, tag, chart=True):
    society = make_society(db, f"Share Post {tag}")
    wing = make_wing(db, society.id, f"W{tag}")
    who = make_user(db, f"adm@sp{tag}.test", role="Society Admin")
    who["user"].society_id = society.id
    db.commit()
    svc = AccountsService(db)
    if chart:
        svc.ensure_chart(society.id)
        db.commit()
    return society, make_flat(db, wing.id, "101"), who["headers"], svc


def _cert(client, h, flat, number="1", **over):
    body = {"flat_id": str(flat.id), "holder_name": "Asha Mehta", "certificate_number": number, "share_count": 5,
            "face_value": "50.00", "issue_date": LONG_AGO, **over}
    return client.post(f"{S}/certificates", headers=h, json=body)


def _bal(svc, society, key):
    return svc.balances(society.id)[svc.system_account(society.id, key).id]


def _live(db, society, source_type):
    return db.query(Voucher).filter(Voucher.society_id == society.id, Voucher.source_type == source_type,
                                    Voucher.is_cancelled == False).all()  # noqa: E712


def test_issuing_a_certificate_books_the_share_money(client, db):
    society, flat, h, svc = _rig(db, "a")
    r = _cert(client, h, flat)
    assert r.status_code == 201
    v = _live(db, society, "share_issue")
    assert len(v) == 1 and D(v[0].amount) == D(250)
    assert _bal(svc, society, "share_capital") == D(-250)                  # capital is a credit
    assert _bal(svc, society, "bank") == D(250)


def test_cash_payment_goes_to_cash_in_hand(client, db):
    society, flat, h, svc = _rig(db, "b")
    _cert(client, h, flat, payment_mode="cash")
    assert _bal(svc, society, "cash") == D(250) and _bal(svc, society, "bank") == D(0)


def test_a_replacement_certificate_can_be_issued_without_counting_the_capital_twice(client, db):
    society, flat, h, svc = _rig(db, "c")
    first = _cert(client, h, flat).json()
    assert client.post(f"{S}/certificates/{first['id']}/cancel", headers=h,
                       json={"ended_on": date.today().isoformat(), "reason": "Lost"}).status_code == 200
    assert _cert(client, h, flat, "2", record_payment=False).status_code == 201
    assert len(_live(db, society, "share_issue")) == 1 and _bal(svc, society, "share_capital") == D(-250)


def test_a_refund_on_cancellation_pays_the_money_back(client, db):
    society, flat, h, svc = _rig(db, "d")
    c = _cert(client, h, flat).json()
    r = client.post(f"{S}/certificates/{c['id']}/cancel", headers=h,
                    json={"ended_on": date.today().isoformat(), "reason": "Member ceased", "refund": True})
    assert r.status_code == 200
    assert len(_live(db, society, "share_refund")) == 1
    assert _bal(svc, society, "share_capital") == D(0) and _bal(svc, society, "bank") == D(0)


def test_cancelling_without_a_refund_posts_nothing(client, db):
    society, flat, h, svc = _rig(db, "e")
    c = _cert(client, h, flat).json()
    client.post(f"{S}/certificates/{c['id']}/cancel", headers=h,
                json={"ended_on": date.today().isoformat(), "reason": "Lost"})
    assert _live(db, society, "share_refund") == [] and _bal(svc, society, "share_capital") == D(-250)


def test_a_transfer_does_not_change_the_capital(client, db):
    society, flat, h, svc = _rig(db, "f")
    c = _cert(client, h, flat).json()
    r = client.post(f"{S}/certificates/{c['id']}/transfer", headers=h,
                    json={"flat_id": str(flat.id), "holder_name": "Ravi Shah", "certificate_number": "2", "share_count": 5,
                          "face_value": "50.00", "issue_date": date.today().isoformat()})
    assert r.status_code == 201, r.text
    assert len(_live(db, society, "share_issue")) == 1 and _bal(svc, society, "share_capital") == D(-250)


def test_a_posting_failure_never_stops_the_register(client, db):
    society, flat, h, svc = _rig(db, "g", chart=False)
    assert _cert(client, h, flat).status_code == 201
