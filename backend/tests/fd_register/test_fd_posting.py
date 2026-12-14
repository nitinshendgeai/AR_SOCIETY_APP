"""Fixed deposits post to the books by themselves (design: docs/audit/ACCOUNTS_AGENT_AUTOPOSTING_DESIGN.md §3.3)."""
from datetime import date, timedelta
from decimal import Decimal as D

from app.modules.accounts.models.accounts import Voucher
from app.modules.accounts.services.accounts_service import AccountsService
from tests.conftest import make_society, make_user

API = "/api/v1/fixed-deposits"
TODAY = date.today()


def _setup(db, tag):
    society = make_society(db, f"FD Post {tag}")
    who = make_user(db, f"adm@fdp{tag}.test", role="Society Admin")
    who["user"].society_id = society.id
    db.commit()
    svc = AccountsService(db)
    svc.ensure_chart(society.id)
    db.commit()
    return society, who["headers"], svc


def _body(**over):
    return {"bank_name": "Cosmos Bank", "fd_number": "FD-1", "purpose": "Sinking fund", "principal": "100000", "rate_pct": "7",
            "interest_payout": "cumulative", "compounding": "quarterly", "start_date": str(TODAY - timedelta(days=100)),
            "maturity_date": str(TODAY + timedelta(days=265)), **over}


def _bal(db, svc, society, key):
    """Signed balance: debit-natured ledgers positive, a credit-natured one (income) negative as a debit-minus-credit figure."""
    return svc.balances(society.id)[svc.system_account(society.id, key).id]


def _live(db, society, source_type):
    return db.query(Voucher).filter(Voucher.society_id == society.id, Voucher.source_type == source_type,
                                    Voucher.is_cancelled == False).all()  # noqa: E712


def test_a_new_deposit_moves_money_from_the_bank_to_the_fd_ledger(client, db):
    society, h, svc = _setup(db, "p1")
    bank_before = _bal(db, svc, society, "fixed_deposits")
    fd = client.post(API, headers=h, json=_body()).json()
    v = _live(db, society, "fd_principal")
    assert len(v) == 1 and v[0].source_id.hex == fd["id"].replace("-", "") and D(v[0].amount) == D(100000)
    assert _bal(db, svc, society, "fixed_deposits") - bank_before == D(100000)
    # editing without changing money does not post twice; changing the principal replaces the entry
    assert client.put(f"{API}/{fd['id']}", headers=h, json=_body(notes="x")).status_code == 200
    assert len(_live(db, society, "fd_principal")) == 1
    assert client.put(f"{API}/{fd['id']}", headers=h, json=_body(principal="120000")).status_code == 200
    v = _live(db, society, "fd_principal")
    assert len(v) == 1 and D(v[0].amount) == D(120000)
    assert _bal(db, svc, society, "fixed_deposits") - bank_before == D(120000)


def test_cancelling_a_deposit_entered_in_error_takes_the_entry_back(client, db):
    society, h, svc = _setup(db, "p2")
    before = _bal(db, svc, society, "fixed_deposits")
    fd = client.post(API, headers=h, json=_body()).json()
    assert client.post(f"{API}/{fd['id']}/cancel", headers=h, json={"reason": "Entered twice"}).status_code == 200
    assert _live(db, society, "fd_principal") == []
    assert _bal(db, svc, society, "fixed_deposits") == before


def test_interest_posts_income_and_tax_receivable_and_can_be_removed(client, db):
    society, h, svc = _setup(db, "p3")
    fd = client.post(API, headers=h, json=_body(interest_payout="quarterly")).json()
    inc_before, tds_before = _bal(db, svc, society, "interest_fd"), _bal(db, svc, society, "tds_receivable")
    got = client.post(f"{API}/{fd['id']}/interest", headers=h,
                      json={"received_on": str(TODAY - timedelta(days=10)), "amount": "1750", "tds": "175"}).json()
    assert len(_live(db, society, "fd_interest")) == 1
    assert _bal(db, svc, society, "interest_fd") - inc_before == D(-1750)         # income is a credit: negative
    assert _bal(db, svc, society, "tds_receivable") - tds_before == D(175)
    assert client.delete(f"{API}/{fd['id']}/interest/{got['interest'][0]['id']}", headers=h).status_code == 200
    assert _live(db, society, "fd_interest") == []
    assert _bal(db, svc, society, "interest_fd") == inc_before


def test_closing_a_matured_deposit_returns_principal_and_books_the_interest(client, db):
    society, h, svc = _setup(db, "p4")
    fd = client.post(API, headers=h, json=_body(start_date=str(TODAY - timedelta(days=365)),
                                                maturity_date=str(TODAY - timedelta(days=1)))).json()
    inc_before = _bal(db, svc, society, "interest_fd")
    r = client.post(f"{API}/{fd['id']}/close", headers=h,
                    json={"closed_on": str(TODAY), "amount_received": "106300", "interest": "7000", "tds": "700"})
    assert r.status_code == 200
    v = _live(db, society, "fd_close")
    assert len(v) == 1
    assert _bal(db, svc, society, "fixed_deposits") == D(0)                       # principal came back out of the ledger
    assert _bal(db, svc, society, "interest_fd") - inc_before == D(-7000)         # credit of 106300 + 700 tax - 100000 principal


def test_closing_early_for_less_than_principal_plus_tax_books_a_loss(client, db):
    society, h, svc = _setup(db, "p5")
    fd = client.post(API, headers=h, json=_body()).json()
    inc_before = _bal(db, svc, society, "interest_fd")
    client.post(f"{API}/{fd['id']}/close", headers=h,
                json={"closed_on": str(TODAY), "amount_received": "99000", "interest": "0", "reason": "Needed for repairs"})
    assert _bal(db, svc, society, "fixed_deposits") == D(0)
    assert _bal(db, svc, society, "interest_fd") - inc_before == D(1000)          # a debit: the penalty reduces interest income


def test_a_renewal_closes_the_old_deposit_and_places_the_new_one(client, db):
    society, h, svc = _setup(db, "p6")
    old = client.post(API, headers=h, json=_body(start_date=str(TODAY - timedelta(days=365)),
                                                 maturity_date=str(TODAY - timedelta(days=1)))).json()
    body = {"closed_on": str(TODAY), "amount_received": "107000", "interest": "7000", "new_fd_number": "FD-NEW",
            "new_principal": "107000", "new_rate_pct": "7", "new_interest_payout": "cumulative", "new_compounding": "quarterly",
            "new_maturity_date": str(TODAY + timedelta(days=365))}
    assert client.post(f"{API}/{old['id']}/renew", headers=h, json=body).status_code == 200
    assert len(_live(db, society, "fd_close")) == 1 and len(_live(db, society, "fd_principal")) == 2
    assert _bal(db, svc, society, "fixed_deposits") == D(107000)                  # only the new deposit remains


def test_a_posting_failure_never_stops_the_register(client, db):
    society = make_society(db, "FD Post nochart")
    who = make_user(db, "adm@fdpnochart.test", role="Society Admin")
    who["user"].society_id = society.id
    db.commit()
    r = client.post(API, headers=who["headers"], json=_body())                       # no chart of accounts, no bank
    assert r.status_code == 201
