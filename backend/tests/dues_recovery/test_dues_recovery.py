"""First and final dues notices, instalment payment plans and the overview that ties them together."""
from datetime import date, timedelta
from decimal import Decimal as D

from app.models.notification import Notification
from app.modules.billing.models.billing import BillStatus, InterestWaiver, MaintenanceBill
from app.modules.dues_recovery.models.dues_recovery import DuesNotice
from tests.billing.test_defaulters import _two_cycles
from tests.conftest import make_user

API = "/api/v1/dues-recovery"
TODAY = date.today()


def _rig(client, db, tag):
    society, flat1, flat2, manager, resident = _two_cycles(client, db, tag)
    admin = make_user(db, f"adm@dr{tag}.test", role="Society Admin")
    admin["user"].society_id = society.id
    db.commit()
    return society, flat1, flat2, admin["headers"], str(society.id)


def _plan_body(flat, **over):
    return {"flat_id": str(flat.id), "instalment_count": 4, "first_due_on": str(TODAY + timedelta(days=10)),
            "approval_reference": "Committee meeting 5, item 3", **over}


def test_the_overview_says_what_to_do_next(client, db):
    society, f1, f2, h, sid = _rig(client, db, "dr1")
    data = client.get(f"{API}/society/{sid}/overview", headers=h).json()
    assert data["flats"] == 1 and D(data["in_default"]) == D("2500")
    row = data["rows"][0]
    assert row["flat_id"] == str(f1.id) and row["next_step"] == "first_notice" and row["last_notice"] is None


def test_a_final_notice_must_follow_a_first_notice_whose_time_has_run_out(client, db):
    society, f1, f2, h, sid = _rig(client, db, "dr2")
    assert client.post(f"{API}/notices", headers=h, json={"flat_id": str(f1.id), "stage": "final"}).status_code == 409
    first = client.post(f"{API}/notices", headers=h, json={"flat_id": str(f1.id), "stage": "first", "pay_within_days": 10})
    assert first.status_code == 201
    n = first.json()
    assert n["stage_label"] == "First notice" and n["notice_number"].startswith("DN/") and D(n["total_due"]) == D("5000")
    assert n["notified"] == 1                                      # Asha Rao has a login
    assert db.query(Notification).filter(Notification.module == "dues_notice").count() == 1
    assert client.get(f"{API}/society/{sid}/overview", headers=h).json()["rows"][0]["next_step"] == "wait"
    assert client.post(f"{API}/notices", headers=h, json={"flat_id": str(f1.id), "stage": "final"}).status_code == 409
    row = db.query(DuesNotice).one()
    row.pay_by = TODAY - timedelta(days=1)                         # the time the first notice gave has passed
    db.commit()
    assert client.get(f"{API}/society/{sid}/overview", headers=h).json()["rows"][0]["next_step"] == "final_notice"
    final = client.post(f"{API}/notices", headers=h, json={"flat_id": str(f1.id), "stage": "final", "delivery_mode": "hand",
                                                          "send_in_app": False})
    assert final.status_code == 201 and final.json()["notified"] == 0 and final.json()["delivery_mode"] == "hand"
    row = db.query(DuesNotice).filter_by(stage="final").one()
    row.pay_by = TODAY - timedelta(days=1)
    db.commit()
    assert client.get(f"{API}/society/{sid}/overview", headers=h).json()["rows"][0]["next_step"] == "escalate"
    assert len(client.get(f"{API}/notices/society/{sid}", headers=h).json()) == 2


def test_no_notice_for_a_flat_that_is_not_overdue(client, db):
    society, f1, f2, h, sid = _rig(client, db, "dr3")
    other = db.query(MaintenanceBill).filter_by(flat_id=f2.id).all()
    for b in other:
        b.due_date = TODAY + timedelta(days=5)
    db.commit()
    r = client.post(f"{API}/notices", headers=h, json={"flat_id": str(f2.id), "stage": "first"})
    assert r.status_code == 409 and "no dues past" in r.json()["detail"]


def test_the_notice_pdf_and_withdrawing(client, db):
    society, f1, f2, h, sid = _rig(client, db, "dr4")
    n = client.post(f"{API}/notices", headers=h, json={"flat_id": str(f1.id), "stage": "first"}).json()
    pdf = client.get(f"{API}/notices/{n['id']}/pdf", headers=h)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    from io import BytesIO
    from pdfminer.high_level import extract_text
    text = extract_text(BytesIO(pdf.content))
    assert "FIRST NOTICE" in text and n["notice_number"] in text and "5,000.00" in text
    assert client.post(f"{API}/notices/{n['id']}/withdraw", headers=h, json={"reason": " "}).status_code == 422
    w = client.post(f"{API}/notices/{n['id']}/withdraw", headers=h, json={"reason": "Sent in error"}).json()
    assert w["status"] == "withdrawn"
    assert client.post(f"{API}/notices/{n['id']}/withdraw", headers=h, json={"reason": "again"}).status_code == 409
    assert client.get(f"{API}/society/{sid}/overview", headers=h).json()["rows"][0]["next_step"] == "first_notice"


def test_a_plan_splits_the_dues_and_follows_the_bills(client, db):
    society, f1, f2, h, sid = _rig(client, db, "dr5")
    pre = client.post(f"{API}/plans/preview", headers=h, json=_plan_body(f1)).json()
    assert D(pre["total"]) == D("5000") and [D(i["amount"]) for i in pre["instalments"]] == [D(1250)] * 4
    p = client.post(f"{API}/plans", headers=h, json=_plan_body(f1))
    assert p.status_code == 201
    plan = p.json()
    assert plan["health"] == "on_track" and D(plan["paid"]) == 0 and len(plan["bills"]) == 2
    assert client.post(f"{API}/plans", headers=h, json=_plan_body(f1)).status_code == 409        # one at a time
    assert client.post(f"{API}/notices", headers=h, json={"flat_id": str(f1.id), "stage": "first"}).status_code == 409
    row = client.get(f"{API}/society/{sid}/overview", headers=h).json()["rows"][0]
    assert row["next_step"] == "on_plan" and row["plan"]["plan_number"] == plan["plan_number"]

    # the member pays one bill in full: two instalments' worth
    bill = db.query(MaintenanceBill).filter_by(flat_id=f1.id).order_by(MaintenanceBill.due_date).first()
    bill.paid_amount, bill.outstanding, bill.bill_status = bill.total_amount, D(0), BillStatus.PAID
    db.commit()
    got = client.get(f"{API}/plans/{plan['id']}", headers=h).json()
    assert D(got["paid"]) == D("2500") and [i["state"] for i in got["instalments"]][:2] == ["paid", "paid"]
    # the other bill is paid too: the plan completes by itself
    for b in db.query(MaintenanceBill).filter_by(flat_id=f1.id).all():
        b.paid_amount, b.outstanding, b.bill_status = b.total_amount, D(0), BillStatus.PAID
    db.commit()
    done = client.get(f"{API}/plans/{plan['id']}", headers=h).json()
    assert done["status"] == "completed" and done["health"] == "done" and D(done["outstanding"]) == 0


def test_a_plan_falls_behind_and_can_be_broken(client, db):
    society, f1, f2, h, sid = _rig(client, db, "dr6")
    plan = client.post(f"{API}/plans", headers=h, json=_plan_body(f1, first_due_on=str(TODAY), waive_interest=True)).json()
    assert db.query(InterestWaiver).filter_by(flat_id=f1.id, status="active").count() == 1
    from app.modules.dues_recovery.models.dues_recovery import PaymentPlanInstalment
    first = db.query(PaymentPlanInstalment).filter_by(no=1).one()
    first.due_on = TODAY - timedelta(days=20)                       # missed, and beyond the 7 days' grace
    db.commit()
    got = client.get(f"{API}/plans/{plan['id']}", headers=h).json()
    assert got["health"] == "behind" and got["instalments"][0]["state"] == "overdue"
    assert client.get(f"{API}/society/{sid}/overview", headers=h).json()["rows"][0]["next_step"] == "chase_plan"
    assert client.post(f"{API}/plans/{plan['id']}/broken", headers=h, json={"reason": ""}).status_code == 422
    broken = client.post(f"{API}/plans/{plan['id']}/broken", headers=h, json={"reason": "Missed two instalments"}).json()
    assert broken["status"] == "broken" and broken["health"] == "closed"
    assert db.query(InterestWaiver).filter_by(flat_id=f1.id, status="active").count() == 0      # the concession ends
    assert client.post(f"{API}/plans/{plan['id']}/cancel", headers=h, json={"reason": "x"}).status_code == 409
    assert client.get(f"{API}/society/{sid}/overview", headers=h).json()["rows"][0]["next_step"] == "first_notice"


def test_plan_inputs_are_checked(client, db):
    society, f1, f2, h, sid = _rig(client, db, "dr7")
    for bad in ({"instalment_count": 1}, {"instalment_count": 25}, {"approval_reference": " "},
                {"first_due_on": str(TODAY - timedelta(days=3))}, {"agreed_on": str(TODAY + timedelta(days=1))}):
        assert client.post(f"{API}/plans", headers=h, json=_plan_body(f1, **bad)).status_code in (409, 422), bad
    none = client.post(f"{API}/plans", headers=h, json=_plan_body(f2))        # flat 102 has dues too, so fine
    assert none.status_code == 201
    odd = client.post(f"{API}/plans/preview", headers=h, json=_plan_body(f2, instalment_count=3)).json()
    assert sum(D(i["amount"]) for i in odd["instalments"]) == D(odd["total"])


def test_other_societies_are_out_of_reach(client, db):
    society, f1, f2, h, sid = _rig(client, db, "dr8")
    s2, g1, g2, h2, sid2 = _rig(client, db, "dr9")
    assert client.get(f"{API}/society/{sid}/overview", headers=h2).status_code in (403, 404)
    assert client.post(f"{API}/notices", headers=h2, json={"flat_id": str(f1.id), "stage": "first"}).status_code in (403, 404)
    plan = client.post(f"{API}/plans", headers=h, json=_plan_body(f1)).json()
    assert client.get(f"{API}/plans/{plan['id']}", headers=h2).status_code in (403, 404)
