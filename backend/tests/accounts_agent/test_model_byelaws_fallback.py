"""When no bye-laws are loaded the assistant falls back to the standard 2014 model bye-laws kept with the app. The text is
the real document, loaded unverified and labelled as the model text; a society's own bye-laws still outrank it."""
import pytest

from app.modules.accounts_agent.assist import bylaws
from app.modules.accounts_agent.legal import model_byelaws
from app.modules.accounts_agent.legal.models import LegalClause, LegalDocument
from app.modules.accounts_agent.services.engine import get_settings
from tests.accounts_agent.legal_helpers import LRig

API = "/api/v1/accounts-agent"


@pytest.fixture
def rig(db):
    return LRig(db, "mbl")


def _ask(db, rig, question):
    return bylaws.ask(db, rig.sid, question, rig.admin["user"], get_settings(db, rig.sid))


def _model_docs(db):
    return db.query(LegalDocument).filter(LegalDocument.document_type == "MODEL_BYELAWS").all()


def test_the_bundled_copy_is_cut_into_all_170_bye_laws_in_order(db):
    from app.modules.accounts_agent.legal import documents
    ex = documents.extract("m.pdf", model_byelaws.PDF_PATH.read_bytes())
    rows = model_byelaws.segment(ex["pages"])
    refs = [r["clause_ref"] for r in rows if r["clause_ref"].isdigit()]
    assert refs == [str(i) for i in range(1, 171)]
    by = {r["clause_ref"]: r for r in rows}
    assert "levy" in (by["64"]["text"] + by["66"]["text"] + by["67"]["text"]).lower() or "charges" in by["66"]["text"].lower()
    assert all(len(r["text"]) <= model_byelaws.MAX_CLAUSE_CHARS for r in rows)
    assert any(r["clause_ref"].startswith("Forms") for r in rows)           # the nomination and transfer forms are searchable too


def test_nothing_loaded_loads_the_model_bye_laws_once_and_answers_from_them(rig, db):
    assert _model_docs(db) == []
    out = _ask(db, rig, "How many days notice is needed for the annual general meeting?")
    docs = _model_docs(db)
    assert len(docs) == 1 and docs[0].society_id is None and docs[0].status == "UNVERIFIED"
    assert out["sources"] and all(not s["society_specific"] for s in out["sources"])
    assert any("meeting" in s["text"].lower() for s in out["sources"])
    assert any("model bye-laws" in n.lower() for n in out["notes"])           # applies only if the society adopted them
    assert any("not been checked" in n for n in out["notes"])                 # unverified text is flagged
    _ask(db, rig, "What is the quorum for a general meeting?")
    assert len(_model_docs(db)) == 1                                           # loaded once, shared by every society
    assert db.query(LegalClause).filter(LegalClause.document_id == docs[0].id).count() >= 170


def test_it_is_not_loaded_when_the_society_has_its_own_bye_laws_or_a_model_already(rig, db):
    from tests.accounts_agent.test_assist import _model
    _model(rig)
    db.commit()
    before = len(_model_docs(db))
    _ask(db, rig, "notice of general meeting")
    assert len(_model_docs(db)) == before


def test_a_societys_own_bye_laws_outrank_the_bundled_model(rig, db):
    from tests.accounts_agent.test_assist import _registered
    _ask(db, rig, "non-occupancy charges when a flat is let")                  # loads the bundled model
    _registered(rig)
    db.commit()
    out = _ask(db, rig, "non-occupancy charges when a flat is let on leave and licence")
    assert out["sources"][0]["society_specific"] is True


def test_if_the_bundled_file_is_missing_the_assistant_still_answers_that_the_library_is_empty(rig, db, monkeypatch, tmp_path):
    monkeypatch.setattr(model_byelaws, "PDF_PATH", tmp_path / "gone.pdf")
    out = _ask(db, rig, "quorum")
    assert out["sources"] == [] and "No bye-laws are in the Legal Library" in out["answer"]
    assert _model_docs(db) == []


def test_the_api_answers_a_member_from_the_model_bye_laws(client, rig, db):
    r = client.post(f"{API}/bylaws/ask", json={"question": "Who can be removed from the committee and how?"},
                    headers=rig.admin["headers"])
    assert r.status_code == 200 and r.json()["sources"]
