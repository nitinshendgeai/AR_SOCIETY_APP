from datetime import date
from decimal import Decimal
from typing import List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.core.tenant_scope import assert_society_access, resolve_create_society_id
from app.models.audit_log import AuditAction
from app.models.flat import Flat
from app.models.user import User
from app.models.wing import Wing
from app.modules.accounts.services.postings import AccountPostings
from app.modules.shares.models.shares import CERT_STATUS_LABELS, ShareCertificate, ShareNominee
from app.modules.shares.schemas.shares import (
    CertificateCreate, CertificateEnd, CertificateOut, CertificateTransfer, LedgerLine, LedgerOut,
    NomineeCreate, NomineeOut, NomineeRegisterOut, NomineeRegisterRow, NomineeUpdate,
)
from app.services.audit_service import AuditService

ZERO = Decimal("0.00")
HUNDRED = Decimal("100.00")


def _natural(s: str):
    import re
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", s)]


def _label(flat: Flat) -> str:
    wing = flat.wing.name if flat.wing else ""
    return f"{wing} {flat.flat_number}".strip()


def _age_years(dob: date, today: date) -> int:
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


class ShareService:
    def __init__(self, db: Session):
        self.db = db

    def _audit(self, action, obj, entity_type, user, request=None, **kw):
        AuditService.log(db=self.db, action=action, module="shares", entity_id=str(obj.id),
                         entity_type=entity_type, user=user, request=request, **kw)

    # ── helpers ──────────────────────────────────────────────────────────────

    def _flat(self, flat_id: UUID, society_id: UUID) -> Flat:
        """The flat, which must belong to the society (404 otherwise, as for one that doesn't exist)."""
        flat = (self.db.query(Flat).options(joinedload(Flat.wing)).join(Wing, Flat.wing_id == Wing.id)
                .filter(Flat.id == flat_id, Wing.society_id == society_id).first())
        if not flat:
            raise HTTPException(404, "Flat not found")
        return flat

    def _cert_out(self, c: ShareCertificate) -> CertificateOut:
        return CertificateOut(
            id=c.id, created_at=c.created_at, updated_at=c.updated_at, is_active=c.is_active,
            society_id=c.society_id, flat_id=c.flat_id, flat_label=_label(c.flat), holder_name=c.holder_name,
            certificate_number=c.certificate_number, share_count=c.share_count, face_value=c.face_value,
            amount=(c.face_value * c.share_count).quantize(ZERO), distinctive_from=c.distinctive_from,
            distinctive_to=c.distinctive_to, issue_date=c.issue_date, status=c.status,
            status_label=CERT_STATUS_LABELS.get(c.status, c.status), ended_on=c.ended_on,
            ended_reason=c.ended_reason, replaced_by_id=c.replaced_by_id, remarks=c.remarks)

    def _certs(self, society_id: UUID):
        return (self.db.query(ShareCertificate).options(joinedload(ShareCertificate.flat).joinedload(Flat.wing))
                .filter(ShareCertificate.society_id == society_id))

    def _get_cert(self, cert_id: UUID, user: User) -> ShareCertificate:
        c = (self.db.query(ShareCertificate).options(joinedload(ShareCertificate.flat).joinedload(Flat.wing))
             .filter(ShareCertificate.id == cert_id).first())
        if not c or (user.society_id is not None and c.society_id != user.society_id):
            raise HTTPException(404, "Share certificate not found")
        return c

    def _check_free(self, society_id: UUID, number: str, a: Optional[int], b: Optional[int],
                    exclude_id: Optional[UUID] = None) -> None:
        """The certificate number and the distinctive share numbers must not already be in force."""
        live = self._certs(society_id).filter(ShareCertificate.status == "issued")
        if exclude_id:
            live = live.filter(ShareCertificate.id != exclude_id)
        for c in live.all():
            if c.certificate_number.lower() == number.lower():
                raise HTTPException(409, f"Certificate {number} is already in force")
            if a is not None and c.distinctive_from is not None and a <= c.distinctive_to and b >= c.distinctive_from:
                raise HTTPException(
                    409, f"Share numbers {a} to {b} overlap certificate {c.certificate_number} "
                         f"({c.distinctive_from} to {c.distinctive_to})")

    # ── certificates ─────────────────────────────────────────────────────────

    def issue(self, data: CertificateCreate, user: User, request=None) -> CertificateOut:
        society_id = resolve_create_society_id(user, data.society_id)
        flat = self._flat(data.flat_id, society_id)
        self._check_free(society_id, data.certificate_number, data.distinctive_from, data.distinctive_to)
        cert = ShareCertificate(
            society_id=society_id, flat_id=flat.id, created_by=user.id, status="issued",
            **data.model_dump(exclude={"society_id", "flat_id", "record_payment", "payment_mode"}))
        self.db.add(cert)
        self.db.flush()
        self._audit(AuditAction.CREATE, cert, "ShareCertificate", user, request,
                    new_values={"certificate": cert.certificate_number, "flat": _label(flat)})
        if data.record_payment:
            AccountPostings(self.db).run("post_share_issue", cert, data.payment_mode, user)
        self.db.commit()
        self.db.refresh(cert)
        return self._cert_out(cert)

    def get(self, cert_id: UUID, user: User) -> CertificateOut:
        return self._cert_out(self._get_cert(cert_id, user))

    def list(self, society_id: UUID, user: User, status: Optional[str] = None, flat_id: Optional[UUID] = None,
             q: Optional[str] = None) -> List[CertificateOut]:
        assert_society_access(user, society_id)
        query = self._certs(society_id)
        if status:
            query = query.filter(ShareCertificate.status == status)
        if flat_id:
            query = query.filter(ShareCertificate.flat_id == flat_id)
        if q and q.strip():
            like = f"%{q.strip().lower()}%"
            query = query.filter(func.lower(ShareCertificate.holder_name).like(like)
                                 | func.lower(ShareCertificate.certificate_number).like(like))
        rows = query.all()
        rows.sort(key=lambda c: (_natural(c.certificate_number), c.issue_date))
        return [self._cert_out(c) for c in rows]

    def cancel(self, cert_id: UUID, data: CertificateEnd, user: User, request=None) -> CertificateOut:
        cert = self._get_cert(cert_id, user)
        self._require_in_force(cert)
        self._close(cert, "cancelled", data.ended_on, data.reason)
        self._audit(AuditAction.UPDATE, cert, "ShareCertificate", user, request,
                    new_values={"status": "cancelled", "reason": data.reason, "refund": data.refund})
        if data.refund:
            AccountPostings(self.db).run("post_share_refund", cert, data.refund_mode, user)
        self.db.commit()
        self.db.refresh(cert)
        return self._cert_out(cert)

    def transfer(self, cert_id: UUID, data: CertificateTransfer, user: User, request=None,
                 commit: bool = True) -> CertificateOut:
        """Close a certificate as transferred and issue the new holder's certificate in its place, in one step.
        With `commit=False` the caller owns the transaction (a transfer application completing as a whole)."""
        old = self._get_cert(cert_id, user)
        self._require_in_force(old)
        if data.issue_date < old.issue_date:
            raise HTTPException(422, "The new certificate cannot be dated before the one it replaces")
        self._check_free(old.society_id, data.certificate_number, data.distinctive_from, data.distinctive_to,
                         exclude_id=old.id)
        new = ShareCertificate(society_id=old.society_id, flat_id=old.flat_id, created_by=user.id, status="issued",
                               **data.model_dump())
        self.db.add(new)
        self.db.flush()
        self._close(old, "transferred", data.issue_date,
                    f"Transferred to {data.holder_name} (certificate {data.certificate_number})")
        old.replaced_by_id = new.id
        self._audit(AuditAction.UPDATE, old, "ShareCertificate", user, request,
                    new_values={"status": "transferred", "to": data.holder_name, "new_certificate": new.certificate_number})
        if commit:
            self.db.commit()
            self.db.refresh(new)
        else:
            self.db.flush()
        return self._cert_out(new)

    @staticmethod
    def _require_in_force(cert: ShareCertificate) -> None:
        if cert.status != "issued":
            raise HTTPException(409, f"Certificate {cert.certificate_number} is already {cert.status}")

    @staticmethod
    def _close(cert: ShareCertificate, status: str, on: date, reason: str) -> None:
        if on < cert.issue_date:
            raise HTTPException(422, "A certificate cannot end before it was issued")
        cert.status, cert.ended_on, cert.ended_reason = status, on, reason

    def ledger(self, society_id: UUID, user: User) -> LedgerOut:
        """The shares in force, flat by flat, with the capital they stand for and the flats that hold none."""
        assert_society_access(user, society_id)
        live = self._certs(society_id).filter(ShareCertificate.status == "issued").all()
        live.sort(key=lambda c: (_natural(_label(c.flat)), _natural(c.certificate_number)))
        lines, shares, capital = [], 0, ZERO
        for c in live:
            amount = (c.face_value * c.share_count).quantize(ZERO)
            shares += c.share_count
            capital += amount
            dist = f"{c.distinctive_from} - {c.distinctive_to}" if c.distinctive_from is not None else ""
            lines.append(LedgerLine(flat_id=c.flat_id, flat_label=_label(c.flat), holder_name=c.holder_name,
                                    certificate_number=c.certificate_number, share_count=c.share_count,
                                    amount=amount, distinctive=dist, issue_date=c.issue_date))
        with_shares = {c.flat_id for c in live}
        return LedgerOut(society_id=society_id, lines=lines, total_shares=shares, total_capital=capital,
                         flats_with_shares=len(with_shares),
                         flats_without_shares=self._flats_missing(society_id, with_shares))

    def _flats_missing(self, society_id: UUID, have: set) -> List[str]:
        flats = (self.db.query(Flat).options(joinedload(Flat.wing)).join(Wing, Flat.wing_id == Wing.id)
                 .filter(Wing.society_id == society_id, Flat.is_active == True).all())     # noqa: E712
        return sorted((_label(f) for f in flats if f.id not in have), key=_natural)

    # ── nominees ─────────────────────────────────────────────────────────────

    def _nominee_out(self, n: ShareNominee) -> NomineeOut:
        minor = bool(n.date_of_birth and _age_years(n.date_of_birth, date.today()) < 18)
        return NomineeOut(
            id=n.id, created_at=n.created_at, updated_at=n.updated_at, is_active=n.is_active,
            society_id=n.society_id, flat_id=n.flat_id, flat_label=_label(n.flat), member_name=n.member_name,
            nominee_name=n.nominee_name, relationship_to_member=n.relationship_to_member,
            share_percent=n.share_percent, date_of_birth=n.date_of_birth, is_minor=minor,
            guardian_name=n.guardian_name, phone=n.phone, address=n.address, nomination_date=n.nomination_date,
            remarks=n.remarks)

    def _nominees(self, society_id: UUID):
        return (self.db.query(ShareNominee).options(joinedload(ShareNominee.flat).joinedload(Flat.wing))
                .filter(ShareNominee.society_id == society_id, ShareNominee.is_active == True))   # noqa: E712

    def _get_nominee(self, nominee_id: UUID, user: User) -> ShareNominee:
        n = (self.db.query(ShareNominee).options(joinedload(ShareNominee.flat).joinedload(Flat.wing))
             .filter(ShareNominee.id == nominee_id, ShareNominee.is_active == True).first())    # noqa: E712
        if not n or (user.society_id is not None and n.society_id != user.society_id):
            raise HTTPException(404, "Nominee not found")
        return n

    def _check_total(self, flat_id: UUID, adding: Decimal, exclude_id: Optional[UUID] = None) -> None:
        q = self.db.query(func.coalesce(func.sum(ShareNominee.share_percent), 0)).filter(
            ShareNominee.flat_id == flat_id, ShareNominee.is_active == True)                    # noqa: E712
        if exclude_id:
            q = q.filter(ShareNominee.id != exclude_id)
        total = Decimal(str(q.scalar() or 0)) + adding
        if total > HUNDRED:
            raise HTTPException(409, f"Nominations for this flat would add up to {total}%, more than 100%")

    @staticmethod
    def _need_guardian(dob: Optional[date], guardian: Optional[str]) -> None:
        if dob and _age_years(dob, date.today()) < 18 and not guardian:
            raise HTTPException(422, "A nominee under 18 needs a guardian's name")

    def add_nominee(self, data: NomineeCreate, user: User, request=None) -> NomineeOut:
        society_id = resolve_create_society_id(user, data.society_id)
        flat = self._flat(data.flat_id, society_id)
        self._need_guardian(data.date_of_birth, data.guardian_name)
        self._check_total(flat.id, data.share_percent)
        n = ShareNominee(society_id=society_id, flat_id=flat.id, created_by=user.id,
                         **data.model_dump(exclude={"society_id", "flat_id"}))
        self.db.add(n)
        self.db.flush()
        self._audit(AuditAction.CREATE, n, "ShareNominee", user, request,
                    new_values={"nominee": n.nominee_name, "flat": _label(flat), "percent": str(n.share_percent)})
        self.db.commit()
        self.db.refresh(n)
        return self._nominee_out(n)

    def update_nominee(self, nominee_id: UUID, data: NomineeUpdate, user: User, request=None) -> NomineeOut:
        n = self._get_nominee(nominee_id, user)
        patch = {k: getattr(data, k) for k in data.model_fields_set}
        for required in ("nominee_name", "share_percent"):
            if required in patch and patch[required] is None:
                patch.pop(required)                         # these can't be cleared
        dob = patch.get("date_of_birth", n.date_of_birth)
        self._need_guardian(dob, patch.get("guardian_name", n.guardian_name))
        if "share_percent" in patch:
            self._check_total(n.flat_id, patch["share_percent"], exclude_id=n.id)
        for key, value in patch.items():
            setattr(n, key, value)
        self._audit(AuditAction.UPDATE, n, "ShareNominee", user, request,
                    new_values={k: str(v) for k, v in patch.items()})
        self.db.commit()
        self.db.refresh(n)
        return self._nominee_out(n)

    def remove_nominee(self, nominee_id: UUID, user: User, request=None) -> None:
        n = self._get_nominee(nominee_id, user)
        n.is_active = False
        self._audit(AuditAction.DELETE, n, "ShareNominee", user, request, old_values={"nominee": n.nominee_name})
        self.db.commit()

    def nominee_register(self, society_id: UUID, user: User, flat_id: Optional[UUID] = None) -> NomineeRegisterOut:
        """Nominations flat by flat, whether each adds up to 100%, and the flats with none."""
        assert_society_access(user, society_id)
        query = self._nominees(society_id)
        if flat_id:
            query = query.filter(ShareNominee.flat_id == flat_id)
        by_flat = {}
        for n in query.order_by(ShareNominee.nomination_date, ShareNominee.created_at).all():
            by_flat.setdefault(n.flat_id, []).append(n)
        rows = []
        for fid, items in by_flat.items():
            total = sum((n.share_percent for n in items), ZERO)
            rows.append(NomineeRegisterRow(
                flat_id=fid, flat_label=_label(items[0].flat), member_name=items[0].member_name,
                nominees=[self._nominee_out(n) for n in items], total_percent=total, complete=total == HUNDRED))
        rows.sort(key=lambda r: _natural(r.flat_label))
        missing = [] if flat_id else self._flats_missing(society_id, set(by_flat))
        return NomineeRegisterOut(society_id=society_id, rows=rows, flats_without_nominee=missing)
