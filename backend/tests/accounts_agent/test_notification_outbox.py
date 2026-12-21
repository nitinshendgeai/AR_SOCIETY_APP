"""Durable notification outbox (Prompt 4A) on SQLite: the shared cases, plus the API / visibility cases.
The same cases run on PostgreSQL in test_notification_outbox_pg.py, together with the ones that need real transactions."""
import pytest

from tests.accounts_agent.outbox_cases import *  # noqa: F401,F403 — the shared test functions are collected here
from tests.accounts_agent.outbox_cases import (API, _dead_job, a_pass, audits, failing_for, finding, inbox, jobs, new_rig, officer,
                                               only_enqueue, outbox, worker, notify, make_user, place_in, uuid)


@pytest.fixture
def odb(db):
    return db


def test_dead_jobs_are_listed_to_the_committee_without_their_content(client, db, monkeypatch):
    rig = new_rig(db)
    _, j = _dead_job(db, rig, monkeypatch)
    r = client.get(f"{API}/notification-jobs", headers=rig.admin["headers"])
    assert r.status_code == 200
    body = r.json()
    assert body["dead"] == 1 and body["items"][0]["id"] == str(j.id) and body["items"][0]["status"] == "dead"
    assert body["items"][0]["attempts"] >= 1 and body["items"][0]["last_error"] and body["items"][0]["created_at"]
    assert body["items"][0]["recipients"]["dead"] == 1
    text = r.text
    assert "Test finding" not in text and rig.society.name not in text and "title" not in body["items"][0] and "body" not in body["items"][0]
    st = client.get(f"{API}/status", headers=rig.admin["headers"]).json()["notification_jobs"]
    assert st["dead"] == 1 and st["last_error"]


def test_people_without_committee_rights_and_other_societies_see_nothing(client, db, monkeypatch):
    rig, other = new_rig(db), new_rig(db)
    _, j = _dead_job(db, rig, monkeypatch)
    resident = place_in(db, make_user(db, f"res{uuid.uuid4().hex[:6]}@o.com", role="Resident"), rig.society)
    assert client.get(f"{API}/notification-jobs", headers=resident["headers"]).status_code == 403
    assert client.post(f"{API}/notification-jobs/{j.id}/requeue", headers=resident["headers"]).status_code == 403
    r = client.get(f"{API}/notification-jobs", headers=other.admin["headers"])
    assert r.status_code == 200 and r.json()["items"] == [] and r.json()["dead"] == 0          # another society's admin: nothing
    assert client.post(f"{API}/notification-jobs/{j.id}/requeue", headers=other.admin["headers"]).status_code == 404
    assert client.get(f"{API}/notification-jobs").status_code in (401, 403)


def test_requeue_is_audited_idempotent_bounded_and_never_re_tells_anyone(client, db, monkeypatch):
    rig = new_rig(db)
    t, j = _dead_job(db, rig, monkeypatch)
    r1 = client.post(f"{API}/notification-jobs/{j.id}/requeue", headers=rig.admin["headers"])
    assert r1.status_code == 200 and r1.json()["status"] == "pending" and r1.json()["requeue_count"] == 1
    r2 = client.post(f"{API}/notification-jobs/{j.id}/requeue", headers=rig.admin["headers"])      # a double click
    assert r2.status_code == 200 and r2.json()["requeue_count"] == 1
    assert len(audits(db, rig, "notification_requeued")) == 1
    assert outbox.deliver_due(db, "w") == 1 and len(inbox(db, t)) == 1
    assert client.post(f"{API}/notification-jobs/{j.id}/requeue", headers=rig.admin["headers"]).status_code == 409       # delivered
    assert outbox.deliver_due(db, "w") == 0 and len(inbox(db, t)) == 1


def test_requeue_is_bounded(client, db, monkeypatch):
    rig = new_rig(db)
    t, j = _dead_job(db, rig, monkeypatch)
    failing_for(monkeypatch, [t])
    for i in range(outbox.MAX_REQUEUES):
        assert client.post(f"{API}/notification-jobs/{j.id}/requeue", headers=rig.admin["headers"]).status_code == 200
        for _ in range(worker.MAX_ATTEMPTS + 1):
            a_pass(db)
        db.expire_all()
    assert client.post(f"{API}/notification-jobs/{j.id}/requeue", headers=rig.admin["headers"]).status_code == 409


def test_the_status_counts_waiting_failed_and_dead_alerts(client, db, monkeypatch):
    rig = new_rig(db)
    t = officer(db, rig)
    only_enqueue(db, rig)
    st = client.get(f"{API}/status", headers=rig.admin["headers"]).json()["notification_jobs"]
    assert st["pending"] == 1 and st["failed"] == 0 and st["dead"] == 0 and st["oldest_pending_at"]
    failing_for(monkeypatch, [t])
    outbox.deliver_due(db, "w")
    st = client.get(f"{API}/status", headers=rig.admin["headers"]).json()["notification_jobs"]
    assert st["failed"] == 1 and st["pending"] == 0 and st["last_error"]

