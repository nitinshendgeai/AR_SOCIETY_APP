"""The demo society seed: every demo login signs in, the sample complaints, notices and billing are there, and a
second run adds nothing."""
from app.models.society import AccountStatus, Society
from app.modules.billing.models.billing import BillingCycle, MaintenanceBill, PaymentReceipt
from app.modules.complaint.models.complaint import Complaint
from app.modules.notice.models.notice import Notice
from app.utils import seed_demo
from tests.conftest import TestingSessionLocal


def test_demo_society_seed(client, db, monkeypatch):
    monkeypatch.setattr("app.db.session.get_session_factory", lambda: TestingSessionLocal)
    seed_demo.run()
    db.expire_all()

    society = db.query(Society).filter_by(society_code="ARSDEMO").one()
    assert society.account_status == AccountStatus.ACTIVE and not society.is_trial

    for prefix, _name, _role in seed_demo.DEMO_LOGINS:
        r = client.post("/api/v1/auth/login", json={"email": seed_demo.demo_email(prefix), "password": seed_demo.DEMO_PASSWORD})
        assert r.status_code == 200, (prefix, r.text)

    def counts():
        db.expire_all()
        return (db.query(Complaint).filter_by(society_id=society.id).count(),
                db.query(Notice).filter_by(society_id=society.id).count(),
                db.query(BillingCycle).filter_by(society_id=society.id).count(),
                db.query(MaintenanceBill).filter_by(society_id=society.id).count(),
                db.query(PaymentReceipt).filter_by(society_id=society.id).count())

    first = counts()
    assert first[:3] == (10, 7, 3) and first[3] == 72 and first[4] > 0

    seed_demo.run()                                  # running again adds nothing
    assert counts() == first
