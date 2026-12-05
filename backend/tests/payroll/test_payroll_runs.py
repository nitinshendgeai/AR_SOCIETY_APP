"""Payroll runs: settings, the PF/ESI applicability checker, advances, the monthly run from draft to paid, and the register."""
import calendar
import itertools
from datetime import date, datetime
from decimal import Decimal as D

from tests.conftest import make_society, make_user

P = "/api/v1/payroll"
TODAY = date.today()
_codes = itertools.count(1)
# The month being paid: last month, so it is complete and never in the future.
PREV = date(TODAY.year - 1, 12, 1) if TODAY.month == 1 else date(TODAY.year, TODAY.month - 1, 1)
YEAR, MONTH = PREV.year, PREV.month
DAYS = calendar.monthrange(YEAR, MONTH)[1]


def _admin(db, tag):
    society = make_society(db, f"Payroll Run Society {tag}")
    who = make_user(db, f"adm@payrun{tag}.test", role="Society Admin")
    who["user"].society_id = society.id
    db.commit()
    return society, who["headers"]


def _staff(db, society, name="Ramesh Guard"):
    from app.modules.staff.models.staff import Staff, StaffDepartment, StaffStatus
    n = next(_codes)
    s = Staff(society_id=society.id, employee_code=f"PR{n:05d}", full_name=name, mobile=f"98{n:08d}",
              department=StaffDepartment.SECURITY, status=StaffStatus.ACTIVE)
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


def _structure(client, h, society, staff, **over):
    body = {"society_id": str(society.id), "staff_id": str(staff.id), "effective_from": "2020-01-01", "basic_salary": "12000",
            "hra": "2000", "conveyance": "1000", **over}
    r = client.post(f"{P}/salary-structure", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _attend(db, society, staff, present=26, half=0, leave=0, ot_hours=0.0):
    from app.modules.staff.models.staff import AttendanceStatus, StaffAttendance
    day = itertools.count(1)

    def add(status, hours=None):
        db.add(StaffAttendance(society_id=society.id, staff_id=staff.id, attendance_date=date(YEAR, MONTH, next(day)),
                               status=AttendanceStatus(status), overtime_hours=hours))
    for i in range(present):
        add("overtime" if (ot_hours and i == 0) else "present", ot_hours if (ot_hours and i == 0) else None)
    for _ in range(half):
        add("half_day")
    for _ in range(leave):
        add("leave")
    db.commit()


def _ready(client, db, h, society, name="Ramesh Guard", **attend):
    staff = _staff(db, society, name)
    _structure(client, h, society, staff)
    _attend(db, society, staff, **attend)
    return staff


def _run(client, h, society=None, **over):
    body = {"year": YEAR, "month": MONTH, **over}
    return client.post(f"{P}/runs", headers=h, json=body)


# ── Settings and applicability ───────────────────────────────────────────────

def test_settings_default_until_saved_and_are_validated(client, db):
    society, h = _admin(db, "s1")
    d = client.get(f"{P}/settings/{society.id}", headers=h).json()
    assert d["is_default"] is True and D(d["pf_wage_ceiling"]) == D("15000") and D(d["esi_gross_ceiling"]) == D("21000")
    body = {"pf_wage_ceiling": "18000", "pf_cap_wages": True, "pf_employer_pct": "12", "esi_gross_ceiling": "21000",
            "esi_employer_pct": "3.25", "overtime_multiplier": "2"}
    saved = client.put(f"{P}/settings", headers=h, json=body).json()
    assert saved["is_default"] is False and D(saved["pf_wage_ceiling"]) == D("18000")
    assert client.put(f"{P}/settings", headers=h, json={**body, "overtime_multiplier": "0.5"}).status_code == 422
    assert client.put(f"{P}/settings", headers=h, json={**body, "pf_wage_ceiling": "0"}).status_code == 422
    other, _ = _admin(db, "s1b")
    assert client.get(f"{P}/settings/{other.id}", headers=h).status_code in (403, 404)


def test_the_applicability_checker_explains_pf_and_esi(client, db):
    society, h = _admin(db, "s2")
    low, high = _staff(db, society, "Low Paid"), _staff(db, society, "High Paid")
    _structure(client, h, society, low)
    _structure(client, h, society, high, basic_salary="25000", hra="5000")
    a = client.get(f"{P}/applicability/{low.id}", headers=h).json()
    assert a["pf"]["applies"] is True and a["esi"]["applies"] is True and "within the ESI ceiling" in a["esi"]["reason"]
    b = client.get(f"{P}/applicability/{high.id}", headers=h).json()
    assert b["esi"]["applies"] is False and "above the ESI ceiling" in b["esi"]["reason"]
    assert "capped" in b["pf"]["reason"]
    none = _staff(db, society, "No Structure")
    assert client.get(f"{P}/applicability/{none.id}", headers=h).status_code == 404


# ── Advances ─────────────────────────────────────────────────────────────────

def test_an_advance_is_recorded_validated_and_can_be_waived(client, db):
    society, h = _admin(db, "a1")
    staff = _staff(db, society)
    body = {"staff_id": str(staff.id), "amount": "5000", "given_on": str(TODAY), "monthly_recovery": "1000", "reason": "Medical"}
    r = client.post(f"{P}/advances", headers=h, json=body)
    assert r.status_code == 201, r.text
    adv = r.json()
    assert D(adv["outstanding"]) == D("5000") and adv["status"] == "open" and adv["staff_name"] == "Ramesh Guard"
    assert client.post(f"{P}/advances", headers=h, json={**body, "monthly_recovery": "9000"}).status_code == 422
    assert client.post(f"{P}/advances", headers=h, json={**body, "amount": "0"}).status_code == 422
    assert client.post(f"{P}/advances", headers=h, json={**body, "given_on": str(TODAY.replace(year=TODAY.year + 1))}).status_code == 422
    _, h2 = _admin(db, "a1b")
    assert client.post(f"{P}/advances/{adv['id']}/waive", headers=h2, json={"note": "x"}).status_code == 404
    assert client.post(f"{P}/advances/{adv['id']}/waive", headers=h, json={"note": ""}).status_code == 422
    w = client.post(f"{P}/advances/{adv['id']}/waive", headers=h, json={"note": "Written off by the committee"}).json()
    assert w["status"] == "waived"
    assert client.post(f"{P}/advances/{adv['id']}/waive", headers=h, json={"note": "again"}).status_code == 409
    assert client.get(f"{P}/advances/society/{society.id}?status=open", headers=h).json() == []


# ── A run, from draft to paid ────────────────────────────────────────────────

def test_a_run_calculates_every_staff_member_with_a_structure(client, db):
    society, h = _admin(db, "r1")
    full = _ready(client, db, h, society, "Full Month")
    part = _ready(client, db, h, society, "Half Month", present=13)
    _staff(db, society, "No Structure")
    r = _run(client, h)
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["status"] == "draft" and run["totals"]["staff"] == 2
    slips = {p["staff_name"]: p for p in run["payslips"]}
    assert D(slips["Full Month"]["gross"]) == D("15000.00") and D(slips["Full Month"]["net"]) == D("13447.00")
    assert D(slips["Half Month"]["paid_days"]) == D("13.00") and D(slips["Half Month"]["basic"]) == D("6000.00")
    assert [s["staff_name"] for s in run["skipped"]] == ["No Structure"]
    assert D(run["totals"]["net"]) == sum(D(p["net"]) for p in run["payslips"])
    assert client.get(f"{P}/runs/{run['id']}", headers=h).json()["totals"]["staff"] == 2
    assert [x["month"] for x in client.get(f"{P}/runs/society/{society.id}", headers=h).json()] == [MONTH]


def test_a_month_has_one_run_and_the_future_and_empty_cases_are_refused(client, db):
    society, h = _admin(db, "r2")
    assert _run(client, h).status_code == 422                                   # nobody has a structure yet
    _ready(client, db, h, society)
    assert _run(client, h).status_code == 201
    assert _run(client, h).status_code == 409
    assert _run(client, h, year=TODAY.year + 1, month=1).status_code == 422
    assert _run(client, h, year=YEAR, month=13).status_code == 422


def test_an_adjustment_survives_a_recalculation_and_cannot_push_pay_below_zero(client, db):
    society, h = _admin(db, "r3")
    _ready(client, db, h, society)
    run = _run(client, h).json()
    slip = run["payslips"][0]
    adj = client.post(f"{P}/runs/{run['id']}/payslips/{slip['id']}/adjust", headers=h,
                      json={"bonus": "1000", "other_deduction": "200", "note": "Diwali bonus, uniform"})
    assert adj.status_code == 200, adj.text
    s = adj.json()["payslips"][0]
    assert D(s["bonus"]) == D("1000") and D(s["other_deduction"]) == D("200") and s["adjustment_note"] == "Diwali bonus, uniform"
    assert D(s["gross"]) == D("16000.00")
    again = client.post(f"{P}/runs/{run['id']}/recalculate", headers=h).json()["payslips"][0]
    assert D(again["bonus"]) == D("1000") and D(again["other_deduction"]) == D("200")
    big = client.post(f"{P}/runs/{run['id']}/payslips/{again['id']}/adjust", headers=h,
                      json={"bonus": "0", "other_deduction": "99999"}).json()["payslips"][0]
    assert D(big["net"]) == 0 and any("below zero" in n for n in big["notes"])
    assert client.post(f"{P}/runs/{run['id']}/payslips/00000000-0000-0000-0000-000000000000/adjust", headers=h,
                       json={"bonus": "0", "other_deduction": "0"}).status_code == 404


def test_finalizing_recovers_advances_locks_the_run_and_the_attendance(client, db):
    society, h = _admin(db, "r4")
    staff = _ready(client, db, h, society)
    adv = client.post(f"{P}/advances", headers=h, json={"staff_id": str(staff.id), "amount": "1500", "given_on": str(TODAY),
                                                         "monthly_recovery": "1000"}).json()
    run = _run(client, h).json()
    assert D(run["payslips"][0]["advance_recovery"]) == D("1000.00")
    assert client.get(f"{P}/advances/society/{society.id}", headers=h).json()[0]["recovered"] == "0.00"   # not yet taken
    done = client.post(f"{P}/runs/{run['id']}/finalize", headers=h)
    assert done.status_code == 200 and done.json()["status"] == "finalized" and done.json()["finalized_on"] == str(TODAY)
    a = client.get(f"{P}/advances/society/{society.id}", headers=h).json()[0]
    assert D(a["recovered"]) == D("1000.00") and D(a["outstanding"]) == D("500.00") and a["status"] == "open"
    for call in (lambda: client.post(f"{P}/runs/{run['id']}/finalize", headers=h),
                 lambda: client.post(f"{P}/runs/{run['id']}/recalculate", headers=h),
                 lambda: client.post(f"{P}/runs/{run['id']}/payslips/{run['payslips'][0]['id']}/adjust", headers=h,
                                     json={"bonus": "1", "other_deduction": "0"})):
        assert call().status_code == 409
    summary = client.get(f"/api/v1/payroll/monthly-summary/{staff.id}/{YEAR}/{MONTH}", headers=h).json()
    assert summary["is_finalized"] is True


def test_the_last_instalment_closes_the_advance(client, db):
    society, h = _admin(db, "r5")
    staff = _ready(client, db, h, society)
    client.post(f"{P}/advances", headers=h, json={"staff_id": str(staff.id), "amount": "600", "given_on": str(TODAY),
                                                  "monthly_recovery": "1000".replace("1000", "600")})
    run = _run(client, h).json()
    client.post(f"{P}/runs/{run['id']}/finalize", headers=h)
    a = client.get(f"{P}/advances/society/{society.id}", headers=h).json()[0]
    assert a["status"] == "closed" and D(a["outstanding"]) == 0


def test_payment_follows_finalizing_and_the_run_is_paid_when_every_slip_is(client, db):
    society, h = _admin(db, "r6")
    _ready(client, db, h, society, "Guard One")
    _ready(client, db, h, society, "Guard Two")
    run = _run(client, h).json()
    pay = {"paid_on": str(TODAY), "mode": "bank_transfer", "reference": "NEFT-1"}
    assert client.post(f"{P}/runs/{run['id']}/pay", headers=h, json=pay).status_code == 409     # still a draft
    run = client.post(f"{P}/runs/{run['id']}/finalize", headers=h).json()      # finalizing recalculates: take the new slip ids
    first = run["payslips"][0]["id"]
    part = client.post(f"{P}/runs/{run['id']}/pay", headers=h, json={**pay, "payslip_ids": [first]}).json()
    assert part["status"] == "finalized" and part["totals"]["paid"] == 1
    assert client.post(f"{P}/runs/{run['id']}/pay", headers=h, json={**pay, "payslip_ids": [first]}).status_code == 409
    assert client.post(f"{P}/runs/{run['id']}/pay", headers=h, json={**pay, "paid_on": "2000-01-01"}).status_code == 422
    rest = client.post(f"{P}/runs/{run['id']}/pay", headers=h, json={**pay, "mode": "cash", "reference": None}).json()
    assert rest["status"] == "paid" and rest["totals"]["paid"] == 2 and rest["totals"]["net_paid"] == rest["totals"]["net"]
    assert client.post(f"{P}/runs/{run['id']}/pay", headers=h, json=pay).status_code == 409    # nothing left


def test_the_register_lists_finalized_pay_with_paid_and_unpaid_totals(client, db):
    society, h = _admin(db, "g1")
    _ready(client, db, h, society, "Guard One")
    _ready(client, db, h, society, "Guard Two")
    run = _run(client, h).json()
    assert client.get(f"{P}/register/{society.id}", headers=h).json()["rows"] == []        # drafts are not in the register
    run = client.post(f"{P}/runs/{run['id']}/finalize", headers=h).json()
    client.post(f"{P}/runs/{run['id']}/pay", headers=h, json={
        "paid_on": str(TODAY), "mode": "upi", "reference": "UPI-9", "payslip_ids": [run["payslips"][0]["id"]]})
    reg = client.get(f"{P}/register/{society.id}?year={YEAR}&month={MONTH}", headers=h).json()
    assert len(reg["rows"]) == 2
    assert D(reg["total_net"]) == D(reg["total_paid"]) + D(reg["total_unpaid"]) and D(reg["total_paid"]) > 0
    paid = [r for r in reg["rows"] if r["paid_on"]][0]
    assert paid["pay_mode_label"] == "UPI" and paid["pay_reference"] == "UPI-9"
    assert client.get(f"{P}/register/{society.id}?month=13", headers=h).status_code == 422


def test_overtime_and_leave_flow_into_the_payslip(client, db):
    society, h = _admin(db, "o1")
    _ready(client, db, h, society, present=20, half=2, leave=2, ot_hours=4.0)
    s = _run(client, h).json()["payslips"][0]
    assert D(s["paid_days"]) == D("23.00") and D(s["overtime_hours"]) == D("4.00")
    assert D(s["overtime_pay"]) == D("461.54")                                              # 12,000 / 26 / 8 x 2 x 4


# ── Access ───────────────────────────────────────────────────────────────────

def test_members_and_other_societies_are_kept_out(client, db):
    society, h = _admin(db, "x1")
    _ready(client, db, h, society)
    run = _run(client, h).json()
    res = make_user(db, "res@payrunx1.test", role="Society Member")
    res["user"].society_id = society.id
    db.commit()
    assert client.get(f"{P}/runs/{run['id']}", headers=res["headers"]).status_code == 403
    assert client.get(f"{P}/register/{society.id}", headers=res["headers"]).status_code == 403
    assert client.post(f"{P}/runs", headers=res["headers"], json={"year": YEAR, "month": MONTH}).status_code == 403
    _, outsider = _admin(db, "x1b")
    assert client.get(f"{P}/runs/{run['id']}", headers=outsider).status_code == 404
    assert client.post(f"{P}/runs/{run['id']}/finalize", headers=outsider).status_code == 404
    assert client.get(f"{P}/register/{society.id}", headers=outsider).status_code in (403, 404)


# ── Payslip PDF ──────────────────────────────────────────────────────────────

def _pdf_text(data: bytes) -> str:
    from io import BytesIO
    from pdfminer.high_level import extract_text
    return extract_text(BytesIO(data))


def test_a_payslip_prints_on_the_letterhead_once_finalized(client, db):
    society, h = _admin(db, "f1")
    _ready(client, db, h, society, "Print Me")
    run = _run(client, h).json()
    assert client.get(f"{P}/runs/{run['id']}/payslips/{run['payslips'][0]['id']}/pdf", headers=h).status_code == 409   # draft
    run = client.post(f"{P}/runs/{run['id']}/finalize", headers=h).json()
    slip = run["payslips"][0]
    r = client.get(f"{P}/runs/{run['id']}/payslips/{slip['id']}/pdf", headers=h)
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF")
    assert "payslip-" in r.headers["content-disposition"] and "print-me" in r.headers["content-disposition"]
    text = _pdf_text(r.content)
    assert "PAYSLIP FOR" in text and "Print Me" in text and "NET PAY" in text and "Not yet paid" in text
    assert "13,447.00" in text                                     # the stored net, Indian grouping
    client.post(f"{P}/runs/{run['id']}/pay", headers=h, json={"paid_on": str(TODAY), "mode": "upi", "reference": "UPI-77"})
    paid = _pdf_text(client.get(f"{P}/runs/{run['id']}/payslips/{slip['id']}/pdf", headers=h).content)
    assert "UPI-77" in paid and "Not yet paid" not in paid


def test_a_payslip_pdf_is_scoped_to_the_society(client, db):
    society, h = _admin(db, "f2")
    _ready(client, db, h, society)
    run = _run(client, h).json()
    run = client.post(f"{P}/runs/{run['id']}/finalize", headers=h).json()
    url = f"{P}/runs/{run['id']}/payslips/{run['payslips'][0]['id']}/pdf"
    _, outsider = _admin(db, "f2b")
    assert client.get(url, headers=outsider).status_code == 404
    assert client.get(f"{P}/runs/{run['id']}/payslips/00000000-0000-0000-0000-000000000000/pdf", headers=h).status_code == 404
    res = make_user(db, "res@payrunf2.test", role="Society Member")
    res["user"].society_id = society.id
    db.commit()
    assert client.get(url, headers=res["headers"]).status_code == 403
