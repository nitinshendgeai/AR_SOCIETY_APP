"""The pay calculation on plain numbers: attendance proration, overtime, PF and ESI, and the limits on deductions."""
from decimal import Decimal as D

from app.modules.payroll.services.calculator import Attendance, OpenAdvance, Rules, Structure, calculate

RULES = Rules(pf_ceiling=D(15000), pf_cap=True, pf_employer_pct=D(12), esi_ceiling=D(21000),
              esi_employer_pct=D("3.25"), overtime_multiplier=D(2))


def _s(**kw):
    base = dict(basic=D(12000), hra=D(2000), conveyance=D(1000))
    return Structure(**{**base, **kw})


def test_a_full_month_pays_the_structure_less_pf_and_esi():
    r = calculate(_s(), Attendance(present=26), RULES)
    assert r.paid_days == D("26") and r.gross == D("15000.00")
    assert r.pf_employee == D("1440.00")                  # 12% of 12,000
    assert r.esi_employee == D("113.00")                  # 0.75% of 15,000 = 112.50, rounded up
    assert r.net == D("15000") - D("1440") - D("113")
    assert r.pf_employer == D("1440.00") and r.esi_employer == D("488.00")     # 3.25% of 15,000 = 487.50, up


def test_pay_follows_attendance_with_half_days_leave_and_holidays():
    r = calculate(_s(), Attendance(present=10, half=2, leave=2, holiday=1), RULES)
    assert r.paid_days == D("14.00")                      # 10 + 1 + 2 + 1
    assert r.basic == D("6461.54")                        # 12,000 x 14/26
    assert r.gross == r.basic + r.hra + r.conveyance


def test_paid_days_never_exceed_the_working_days():
    r = calculate(_s(working_days=26), Attendance(present=30), RULES)
    assert r.paid_days == D("26.00") and r.basic == D("12000.00")


def test_overtime_uses_the_structure_rate_or_the_multiplied_hourly_rate():
    a = Attendance(present=26, overtime_hours=D(5))
    assert calculate(_s(overtime_rate=D(100)), a, RULES).overtime_pay == D("500.00")
    r = calculate(_s(), a, RULES)                         # 12,000 / 26 / 8 x 2 = 115.38..., x 5
    assert r.overtime_pay == D("576.92")
    assert r.gross == D("15000.00") + D("576.92")


def test_pf_is_capped_at_the_ceiling_unless_the_society_does_not_cap():
    r = calculate(_s(basic=D(20000)), Attendance(present=26), RULES)
    assert r.pf_employee == D("1800.00") and any("ceiling" in n for n in r.notes)
    uncapped = Rules(**{**RULES.__dict__, "pf_cap": False})
    assert calculate(_s(basic=D(20000)), Attendance(present=26), uncapped).pf_employee == D("2400.00")


def test_esi_does_not_apply_above_the_gross_ceiling():
    r = calculate(_s(basic=D(20000), hra=D(5000)), Attendance(present=26), RULES)      # 25,000 gross
    assert r.esi_applies is False and r.esi_employee == 0 and r.esi_employer == 0
    assert any("ESI ceiling" in n for n in r.notes)


def test_a_zero_rate_switches_pf_or_esi_off():
    r = calculate(_s(pf_pct=D(0), esi_pct=D(0)), Attendance(present=26), RULES)
    assert r.pf_applies is False and r.esi_applies is False and r.net == r.gross


def test_deductions_never_take_pay_below_zero_and_say_so():
    r = calculate(_s(tds=D(500)), Attendance(present=26), RULES, other_deduction=D(50000))
    assert r.net == 0 and r.other_deduction < D(50000)
    assert any("pay does not go below zero" in n for n in r.notes)
    assert r.total_deductions == r.gross


def test_advances_are_recovered_oldest_first_within_their_instalment_and_balance():
    advs = [OpenAdvance("a1", D(1000), D(1500)), OpenAdvance("a2", D(2000), D(500))]
    r = calculate(_s(), Attendance(present=26), RULES, advances=advs)
    assert r.advance_lines == [("a1", D("1000.00")), ("a2", D("500.00"))]      # a2's balance is below its instalment
    assert r.advance_recovery == D("1500.00") and r.net == D("15000") - D("1440") - D("113") - D("1500")


def test_advance_recovery_is_held_back_when_pay_is_too_low():
    r = calculate(_s(basic=D(2000), hra=0, conveyance=0), Attendance(present=26), RULES,
                  advances=[OpenAdvance("a1", D(5000), D(5000))])
    assert r.net == 0 and r.advance_recovery < D(5000) and any("Advance recovery" in n for n in r.notes)


def test_no_paid_days_means_nothing_is_payable():
    r = calculate(_s(), Attendance(absent=26), RULES, advances=[OpenAdvance("a1", D(1000), D(1000))])
    assert r.gross == 0 and r.net == 0 and r.advance_lines == [] and r.notes == ["No paid days this month: nothing is payable."]
