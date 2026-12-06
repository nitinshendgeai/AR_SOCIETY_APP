"""A society with wings, flats, residents, the roles of the workflow and a way to bill a month."""
from datetime import date
from decimal import Decimal

from app.models.resident import Resident
from app.models.wing import Wing
from app.modules.accounts.models.accounts import Account, Voucher, VoucherEntry
from app.modules.accounts.services.accounts_service import AccountsService
from app.modules.billing.models.billing import MaintenanceBill
from tests.conftest import make_flat, make_society, make_user, make_wing, place_in

API = "/api/v1/developer-advance"
BILLING = "/api/v1/billing"


class Rig:
    def __init__(self, client, db, tag, layout=None):
        self.client, self.db, self.tag = client, db, tag
        self.society = make_society(db, f"DevAdv Society {tag}")
        self.sid = str(self.society.id)
        self.flats = {}                 # "A-101" -> Flat
        self.wings = {}
        for wing_name, numbers in (layout or {"A": ["101", "102", "103"], "B": ["101", "102"]}).items():
            from app.models.wing import Wing
            wing = Wing(society_id=self.society.id, name=f"Wing {wing_name}", code=wing_name)
            db.add(wing); db.commit(); db.refresh(wing)
            self.wings[wing_name] = wing
            for n in numbers:
                flat = make_flat(db, wing.id, n)
                self.flats[f"{wing_name}-{n}"] = flat
                db.add(Resident(full_name=f"Owner {wing_name}{n}", flat_id=flat.id, is_primary=True))
        db.commit()
        self.manager = place_in(db, make_user(db, f"mgr@{tag}.com", role="Manager"), self.society)
        self.admin = place_in(db, make_user(db, f"admin@{tag}.com", role="Society Admin"), self.society)
        self.treasurer = place_in(db, make_user(db, f"tre@{tag}.com", role="Committee Treasurer"), self.society)
        self.mh, self.ah, self.th = self.manager["headers"], self.admin["headers"], self.treasurer["headers"]
        self.accounts = AccountsService(db)

    # ── ledgers ───────────────────────────────────────────────────────────────
    def acc(self, key) -> Account:
        return self.accounts.system_account(self.society.id, key)

    def balance(self, key) -> Decimal:
        """Signed (Dr +) General Ledger balance of a system ledger."""
        self.db.expire_all()
        return self.accounts.balances(self.society.id)[self.acc(key).id]

    def flat_balance(self, key, flat_key) -> Decimal:
        a = self.acc(key)
        return self.accounts._movements(self.society.id, group_by=VoucherEntry.account_id, account_id=a.id,
                                        flat_id=self.flats[flat_key].id).get(a.id, Decimal("0"))

    # ── the migration workflow ────────────────────────────────────────────────
    def row(self, flat_key, amount, ref=None, start="2026-12", end="2026-12", paid="2026-03-10"):
        w, n = flat_key.split("-")
        return {"wing": f"Wing {w}", "flat_number": n, "amount": str(amount), "payment_date": paid,
                "payment_reference": ref or f"UTR-{flat_key}-{amount}", "start_period": start, "end_period": end}

    def import_rows(self, rows, developer="Sunrise Developers", dry_run=False):
        r = self.client.post(f"{API}/society/{self.sid}/import",
                             json={"rows": rows, "developer_name": developer, "dry_run": dry_run}, headers=self.mh)
        assert r.status_code == 200, r.text
        return r.json()

    def approved_batch(self, rows, developer="Sunrise Developers", post=True, activate=False):
        out = self.import_rows(rows, developer)
        bid = out["batch"]["id"]
        total = out["batch"]["total_amount"]
        c = self.client
        assert c.post(f"{API}/batches/{bid}/verify", json={}, headers=self.mh).status_code == 200
        r = c.post(f"{API}/batches/{bid}/submit", json={"control_total": total}, headers=self.mh)
        assert r.status_code == 200, r.text
        r = c.post(f"{API}/batches/{bid}/handover", json={"accepted": True, "reference": "Resolution 4 of 2026-12"}, headers=self.ah)
        assert r.status_code == 200, r.text
        r = c.post(f"{API}/batches/{bid}/approve", json={"note": "ok"}, headers=self.ah)
        assert r.status_code == 200, r.text
        if post:
            r = c.post(f"{API}/batches/{bid}/post", json={"activate": activate}, headers=self.th)
            assert r.status_code == 200, r.text
        return bid

    # ── billing ───────────────────────────────────────────────────────────────
    def charge(self, amount="5000.00"):
        r = self.client.post(f"{BILLING}/charges", json={
            "society_id": self.sid, "charge_type": "maintenance", "name": "Maintenance",
            "default_amount": amount, "tax_percent": "0"}, headers=self.mh)
        assert r.status_code == 201, r.text

    def bill_month(self, name, start, end, issue=True):
        """A cycle for the month [start, end]; bills generated and (by default) issued."""
        r = self.client.post(f"{BILLING}/cycles", json={
            "society_id": self.sid, "name": name, "cycle_start": str(start), "cycle_end": str(end),
            "due_date": str(end)}, headers=self.mh)
        assert r.status_code == 201, r.text
        cid = r.json()["id"]
        r = self.client.post(f"{BILLING}/cycles/{cid}/generate-bills", headers=self.mh)
        assert r.status_code == 200, r.text
        if issue:
            r = self.client.post(f"{BILLING}/cycles/{cid}/issue-all", headers=self.mh)
            assert r.status_code == 200, r.text
        return cid

    def bill(self, flat_key, cycle_id=None) -> MaintenanceBill:
        self.db.expire_all()
        q = self.db.query(MaintenanceBill).filter_by(flat_id=self.flats[flat_key].id)
        if cycle_id:
            from uuid import UUID
            q = q.filter_by(cycle_id=UUID(str(cycle_id)))
        return q.order_by(MaintenanceBill.created_at.desc()).first()

    def vouchers(self, source_type):
        self.db.expire_all()
        return self.db.query(Voucher).filter_by(society_id=self.society.id, source_type=source_type).order_by(Voucher.created_at).all()

    def lines(self, voucher):
        return sorted([(e.account.system_key, e.debit, e.credit) for e in voucher.entries], key=lambda t: (t[0], t[1], t[2]))
