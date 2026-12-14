"""The Phase 5 vendor rule on a real PostgreSQL. Skipped unless AGENT_TEST_PG_URL points at a THROWAWAY database."""
import itertools

import pytest

from tests.accounts_agent.helpers import Rig
from tests.accounts_agent.test_phase2_reliability_pg import PG, db, pg  # noqa: F401  (fixtures)
from tests.accounts_agent.test_phase5_posting import (  # noqa: F401  (collected here, run on PostgreSQL)
    test_p3_03_a_creditors_line_without_a_vendor_is_refused,
    test_p3_03_a_vendor_on_the_line_is_accepted_and_the_agent_is_quiet,
    test_p3_03_a_vendor_on_the_voucher_alone_is_not_enough_for_the_line,
    test_p3_03_a_journal_credit_to_creditors_also_needs_the_vendor,
    test_p3_03_editing_cannot_drop_the_vendor_of_a_creditors_line,
)

_n = itertools.count()
pytestmark = pytest.mark.skipif(not PG, reason="AGENT_TEST_PG_URL not set")


@pytest.fixture
def rig(db):
    return Rig(db, f"p5pg{next(_n)}")
