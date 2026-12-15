"""The Phase 4 behaviours on a real PostgreSQL (row locks, real transactions). Skipped unless AGENT_TEST_PG_URL points at a
THROWAWAY database. The tests are the SQLite ones, run against the PostgreSQL `db` fixture."""
import itertools

import pytest

from tests.accounts_agent.helpers import Rig
from tests.accounts_agent.legal_helpers import LRig
from tests.accounts_agent.test_phase2_reliability_pg import PG, db, pg  # noqa: F401  (fixtures)
from tests.accounts_agent.test_phase4_remaining import (  # noqa: F401  (collected here, run on PostgreSQL)
    test_p1_09_a_duplicate_in_a_closed_year_gets_a_reversal_proposal_and_balances_net_to_zero,
    test_p1_09_a_stale_reversal_proposal_is_refused,
    test_p1_10_the_vouchers_maker_cannot_approve_a_correction_someone_else_proposed,
    test_p1_10_an_independent_approver_still_can,
    test_p2_02_working_checks_resolve_their_own_findings_while_a_failed_check_keeps_its_own,
    test_p1_11_a_society_with_nobody_to_alert_is_recorded_and_flagged,
)

_n = itertools.count()
pytestmark = pytest.mark.skipif(not PG, reason="AGENT_TEST_PG_URL not set")


@pytest.fixture
def rig(db):
    return Rig(db, f"p4pg{next(_n)}")


@pytest.fixture
def lrig(db):
    return LRig(db, f"p4lpg{next(_n)}")
