"""Knowledge base (Prompt 5) on a real PostgreSQL: the isolation / approval query, incremental re-indexing and
supersession against real UUID columns and constraints. Skipped unless AGENT_TEST_PG_URL names a THROWAWAY database."""
import os

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.modules.accounts_agent.knowledge import indexer, retrieval
from app.modules.accounts_agent.legal import documents
from app.modules.accounts_agent.legal.models import KnowledgeChunk, KnowledgeDocument
from tests.accounts_agent.legal_helpers import LRig
from tests.accounts_agent.test_knowledge_base import BYELAWS, POLICY

PG = os.environ.get("AGENT_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not PG, reason="AGENT_TEST_PG_URL not set")


@pytest.fixture(scope="module")
def pg():
    import app.models  # noqa: F401
    from app.core.rbac_seed import seed_form_definitions, seed_permission_definitions
    from app.db.base import Base
    engine_ = create_engine(PG)
    Base.metadata.drop_all(engine_)
    Base.metadata.create_all(engine_)
    with engine_.begin() as conn:
        seed_permission_definitions(conn)
        seed_form_definitions(conn)
    yield engine_
    Base.metadata.drop_all(engine_)
    engine_.dispose()


@pytest.fixture
def pgdb(pg):
    with Session(pg) as s:
        yield s


def _doc(db, rig, text, title, *, society=True, dtype="SOCIETY_POLICY"):
    user = (rig.admin["user"])
    d = documents.upload(db, society_id=rig.sid if society else None, user=user, file_name="k.md", data=text.encode(),
                         mime_type="text/markdown", document_type=dtype, title=title)
    if society:
        documents.verify(db, d, user, status="COMMITTEE_APPROVED", verification_status="VERIFIED_SECONDARY_SOURCE",
                         note="Checked against the original")
    else:
        d.status, d.verification_status = "REGISTERED", "VERIFIED_SECONDARY_SOURCE"
        indexer.sync(db, d, None)
    db.commit()
    return d


def test_isolation_approval_and_supersession_on_postgres(pgdb):
    a, b = LRig(pgdb, "pgkbA"), LRig(pgdb, "pgkbB")
    _doc(pgdb, a, BYELAWS, "Model bye-laws", society=False, dtype="MODEL_BYELAWS")
    old = _doc(pgdb, a, POLICY, "A policy")
    other = _doc(pgdb, b, POLICY.replace("fifty", "ninety"), "B policy")
    q = "vendor payment approval above thousand rupees"
    ra = retrieval.search(pgdb, society_id=a.sid, query=q, record=False)["results"]
    rb = retrieval.search(pgdb, society_id=b.sid, query=q, record=False)["results"]
    assert [r["document_id"] for r in ra] == [str(old.id)] and [r["document_id"] for r in rb] == [str(other.id)]
    assert retrieval.search(pgdb, society_id=a.sid, query="sinking fund repairs", record=False)["supported"]
    assert retrieval.search(pgdb, society_id=b.sid, query="sinking fund repairs", record=False)["supported"]
    # approval is re-checked in the query: a document changed behind the index's back disappears
    other.status = "DRAFT"
    pgdb.commit()
    assert not retrieval.search(pgdb, society_id=b.sid, query=q, record=False)["supported"]
    # incremental re-index + supersession
    old.data = POLICY.replace("fifty thousand", "seventy five thousand").encode()
    pgdb.commit()
    res = indexer.sync(pgdb, old, None, force=True)
    pgdb.commit()
    assert res["version"] == 2 and res["added"] == 1 and res["kept"] == 1 and res["removed"] == 1
    new = _doc(pgdb, a, POLICY.replace("fifty", "eighty"), "A policy v2")
    indexer.supersede(pgdb, old, new, a.admin["user"].id)
    pgdb.commit()
    hit = retrieval.search(pgdb, society_id=a.sid, query=q, record=False)["results"]
    assert [r["document_id"] for r in hit] == [str(new.id)] and hit[0]["document_version"] == 3
    assert pgdb.query(KnowledgeChunk).filter_by(document_id=old.id, active=True).count() == 0
    assert pgdb.query(KnowledgeDocument).filter_by(document_id=old.id).one().state == "retired"
