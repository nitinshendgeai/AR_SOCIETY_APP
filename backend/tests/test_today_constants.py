"""The conftest keeps module-level TODAY constants current when a run crosses midnight."""
from datetime import date, timedelta

import tests.conftest as c


def test_constants_follow_the_clock_and_come_back(monkeypatch):
    import tests.payroll.test_payroll_runs as pr          # a date constant, imported by others
    import tests.shares.test_share_register as sh         # an ISO-string constant
    import tests.accounts_agent.test_phase5_posting as p5  # imported `from … import TODAY`
    d0, s0 = pr.TODAY, sh.TODAY
    c._shift_today_constants(2)
    try:
        assert pr.TODAY == d0 + timedelta(days=2) and isinstance(pr.TODAY, date)
        assert sh.TODAY == (date.fromisoformat(s0) + timedelta(days=2)).isoformat() and isinstance(sh.TODAY, str)
        assert p5.TODAY == pr.TODAY
    finally:
        c._shift_today_constants(0)
    assert pr.TODAY == d0 and sh.TODAY == s0 and p5.TODAY == d0
