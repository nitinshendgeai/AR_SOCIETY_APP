"""Interest on arrears is whatever the society's settings say: the rate, the grace days, and nothing else. The same unpaid
bill is charged differently under different settings, and exactly by the formula: principal x rate x days / 365, the days
running from the due date plus the grace days."""
import pytest

from tests.billing.test_maintenance_calculation import _charge, _cycle, _preview, _rig, _settings


def _interest(client, db, tag, **settings):
    society, flats, h = _rig(db, tag, areas=(600,))
    _settings(client, h, society.id, **settings)
    _charge(client, h, society.id, "Maintenance", "fixed", "3650")
    first = _cycle(client, h, society.id, due_offset=-30, name="Earlier")          # fell due 30 days ago, unpaid
    client.post(f"/api/v1/billing/cycles/{first}/generate-bills", headers=h)
    client.post(f"/api/v1/billing/cycles/{first}/issue-all", headers=h)
    flat = _preview(client, h, _cycle(client, h, society.id, name="Current"))["flats"][0]
    lines = [l for l in flat["lines"] if l["description"].startswith("Interest on arrears")]
    return lines[0] if lines else None


@pytest.mark.parametrize("rate,grace,expected", [
    ("12", 0, "36.00"),          # 3,650 x 12% x 30 / 365
    ("18", 0, "54.00"),          # a higher configured rate charges more
    ("6", 0, "18.00"),           # a lower one, less
    ("12", 10, "24.00"),         # 10 days' grace: 20 days count, not 30
    ("18", 5, "45.00"),          # both together: 3,650 x 18% x 25 / 365
])
def test_the_interest_is_the_configured_rate_over_the_days_after_grace(client, db, rate, grace, expected):
    line = _interest(client, db, f"ifc{rate}{grace}", interest_rate_pct=rate, interest_grace_days=grace)
    assert line is not None and line["amount"] == expected
    assert f"@ {rate}% p.a." in line["description"]                               # the bill names the configured rate


def test_a_grace_period_as_long_as_the_delay_charges_nothing(client, db):
    assert _interest(client, db, "ifcg30", interest_rate_pct="12", interest_grace_days=30) is None


def test_a_rate_of_zero_charges_no_interest(client, db):
    assert _interest(client, db, "ifcz", interest_rate_pct="0", interest_grace_days=0) is None


# ── Interest on late payments: the days each part of a bill was unpaid ───────────────────────────────────────────────

from datetime import date, datetime, timedelta

from app.modules.billing.models.billing import MaintenanceBill


def _late_rig(client, db, tag, paid, **settings):
    """One flat; an earlier bill of 3,650 that fell due 30 days ago; `paid` = [(days ago, amount)]; the next bill is
    previewed. The bill was made 40 days ago, so the payments are all after it."""
    society, flats, h = _rig(db, tag, areas=(600,))
    _settings(client, h, society.id, **settings)
    _charge(client, h, society.id, "Maintenance", "fixed", "3650")
    first = _cycle(client, h, society.id, due_offset=-30, name="Earlier")
    client.post(f"/api/v1/billing/cycles/{first}/generate-bills", headers=h)
    client.post(f"/api/v1/billing/cycles/{first}/issue-all", headers=h)
    for b in db.query(MaintenanceBill).filter(MaintenanceBill.society_id == society.id):
        b.created_at = datetime.utcnow() - timedelta(days=40)
    db.commit()
    for ago, amount in paid:
        r = client.post("/api/v1/billing/online-payments", headers=h, data={
            "flat_id": str(flats[0].id), "amount": str(amount), "payment_mode": "cash",
            "payment_date": str(date.today() - timedelta(days=ago))})
        assert r.status_code == 201, r.text
    second = _cycle(client, h, society.id, name="Current")
    return society, h, second


def _interest_of(client, h, cycle_id):
    flat = _preview(client, h, cycle_id)["flats"][0]
    lines = [l for l in flat["lines"] if l["description"].startswith("Interest on arrears")]
    return lines[0]["amount"] if lines else None


def test_a_bill_paid_in_full_late_carries_interest_for_the_days_it_was_late(client, db):
    # due 30 days ago, paid in full 10 days ago: 20 days late
    society, h, second = _late_rig(client, db, "lt1", [(10, "3650")])
    assert _interest_of(client, h, second) == "24.00"                     # 3,650 x 12% x 20 / 365


def test_a_part_payment_stops_interest_on_that_part_from_the_day_it_was_received(client, db):
    # half paid 20 days ago (10 days after the due date): 10 days on all of it, then 20 days on the other half
    society, h, second = _late_rig(client, db, "lt2", [(20, "1825")])
    assert _interest_of(client, h, second) == "24.00"                     # 12.00 + 12.00


def test_a_payment_on_time_or_within_the_grace_days_carries_no_interest(client, db):
    _, h, second = _late_rig(client, db, "lt3", [(30, "3650")])           # paid on the due date
    assert _interest_of(client, h, second) is None
    _, h, second = _late_rig(client, db, "lt4", [(27, "3650")], interest_grace_days=5)   # 3 days late, 5 days' grace
    assert _interest_of(client, h, second) is None


def test_the_late_days_use_the_configured_rate_and_grace_days(client, db):
    _, h, second = _late_rig(client, db, "lt5", [(10, "3650")], interest_rate_pct="18", interest_grace_days=5)
    assert _interest_of(client, h, second) == "27.00"                     # 3,650 x 18% x 15 / 365


def test_late_days_are_charged_once_only(client, db):
    society, h, second = _late_rig(client, db, "lt6", [(10, "3650")])
    assert client.post(f"/api/v1/billing/cycles/{second}/generate-bills", headers=h).status_code == 200
    third = _cycle(client, h, society.id, name="Next")
    assert _interest_of(client, h, third) is None                          # already on the bill just made


def test_a_bill_settled_before_the_flats_previous_bill_is_not_charged_back(client, db):
    society, flats, h = _rig(db, "lt7", areas=(600,))
    _charge(client, h, society.id, "Maintenance", "fixed", "3650")
    first = _cycle(client, h, society.id, due_offset=-30, name="Earlier")
    client.post(f"/api/v1/billing/cycles/{first}/generate-bills", headers=h)
    client.post(f"/api/v1/billing/cycles/{first}/issue-all", headers=h)
    r = client.post("/api/v1/billing/online-payments", headers=h, data={
        "flat_id": str(flats[0].id), "amount": "3650", "payment_mode": "cash",
        "payment_date": str(date.today() - timedelta(days=10))})
    assert r.status_code == 201
    # the flat's previous bill was made after that payment: it saw the bill as paid, so no interest is charged back
    second = _cycle(client, h, society.id, name="Current")
    assert _interest_of(client, h, second) is None
