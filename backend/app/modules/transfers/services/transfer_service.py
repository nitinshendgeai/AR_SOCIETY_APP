from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.tenant_scope import assert_society_access, resolve_create_society_id
from app.models.audit_log import AuditAction
from app.models.flat import Flat
from app.models.user import User
from app.models.wing import Wing
from app.modules.certificates.services.certificate_service import CertificateService, financial_year
from app.modules.shares.models.shares import ShareCertificate
from app.modules.shares.services.share_service import ShareService
from app.modules.transfers.models.transfers import (
    OPEN_STATUSES, STATUS_LABELS, TRANSFER_TYPE_LABELS, TransferApplication, TransferChecklistItem, TransferEvent,
    TransferSettings,
)
from app.modules.transfers.schemas.transfers import (
    Approve, ApplicationCreate, ApplicationOut, ApplicationRow, ApplicationUpdate, CalculateIn, ChecklistItemOut,
    ChecklistSet, Complete, EventOut, FeeBreakdown, FeesPaid, NocIssue, SettingsIn, SettingsOut,
)
from app.services.audit_service import AuditService

ZERO = Decimal("0.00")
CENT = Decimal("0.01")


def _q(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(CENT, rounding=ROUND_HALF_UP)


def _label(flat: Flat) -> str:
    return f"{flat.wing.name if flat.wing else ''} {flat.flat_number}".strip()


def standard_checklist(transfer_type: str) -> List[tuple]:
    """(code, label, required) for the documents a transfer of this kind needs."""
    common = [
        ("application_form", "Transfer application signed by the transferor and the transferee", True),
        ("transferee_kyc", "Transferee's identity and address proof", True),
        ("membership_form", "Membership application and indemnity bond from the transferee", True),
        ("original_share_certificate", "Original share certificate with the signed transfer form", True),
    ]
    specific = {
        "sale": [("sale_agreement", "Agreement for sale (stamped / registered)", True),
                 ("stamp_duty_receipt", "Stamp duty and registration receipt", True),
                 ("lender_noc", "Bank / lender's NOC, if the flat is mortgaged", False)],
        "gift": [("gift_deed", "Gift deed (stamped / registered)", True)],
        "inheritance": [("death_certificate", "Death certificate of the member", True),
                        ("legal_heir_proof", "Legal heir / succession certificate, or probated will", True),
                        ("heirs_consent", "No-objection of the other legal heirs", True)],
        "other": [("supporting_deed", "Deed or order supporting the transfer", True)],
    }[transfer_type]
    return common + specific


class TransferService:
    def __init__(self, db: Session):
        self.db = db

    def _audit(self, action, obj, user, request=None, **kw):
        AuditService.log(db=self.db, action=action, module="transfers", entity_id=str(obj.id),
                         entity_type=type(obj).__name__, user=user, request=request, **kw)

    # ── settings and the calculator ──────────────────────────────────────────

    def get_settings(self, society_id: UUID, user: User) -> SettingsOut:
        assert_society_access(user, society_id)
        row = self.db.query(TransferSettings).filter(TransferSettings.society_id == society_id).first()
        if row is None:
            return SettingsOut(society_id=society_id, transfer_fee=None, entrance_fee=None, share_fee=None,
                               premium_percent=None, premium_cap=None, premium_minimum=None)
        return SettingsOut.model_validate(row)

    def put_settings(self, data: SettingsIn, user: User, request=None) -> SettingsOut:
        society_id = resolve_create_society_id(user, data.society_id)
        row = self.db.query(TransferSettings).filter(TransferSettings.society_id == society_id).first()
        if row is None:
            row = TransferSettings(society_id=society_id)
            self.db.add(row)
        for k in ("transfer_fee", "entrance_fee", "share_fee", "premium_percent", "premium_cap", "premium_minimum"):
            setattr(row, k, getattr(data, k))
        row.updated_by = user.id
        self.db.flush()
        self._audit(AuditAction.UPDATE, row, user, request, new_values=data.model_dump(mode="json", exclude={"society_id"}))
        self.db.commit()
        return SettingsOut.model_validate(row)

    def _fees(self, society_id: UUID, transfer_type: str, consideration: Optional[Decimal]) -> FeeBreakdown:
        s = self.db.query(TransferSettings).filter(TransferSettings.society_id == society_id).first()
        notes: List[str] = []
        fee = _q(s.transfer_fee) if s else ZERO
        entrance = _q(s.entrance_fee) if s else ZERO
        share = _q(s.share_fee) if s else ZERO
        premium = ZERO
        if s is None or s.premium_percent is None:
            notes.append("No transfer premium is set for this society.")
        elif transfer_type not in ("sale", "other"):
            notes.append(f"No premium on a {TRANSFER_TYPE_LABELS[transfer_type].lower()}.")
        elif not consideration:
            notes.append("A premium needs the sale consideration.")
        else:
            premium = _q(Decimal(str(consideration)) * Decimal(str(s.premium_percent)) / Decimal(100))
            if s.premium_minimum is not None and premium < s.premium_minimum:
                premium = _q(s.premium_minimum)
                notes.append("The minimum premium applies.")
            if s.premium_cap is not None and premium > s.premium_cap:
                premium = _q(s.premium_cap)
                notes.append("The premium is held at the society's cap.")
        return FeeBreakdown(transfer_fee=fee, premium=premium, entrance_fee=entrance, share_fee=share,
                            total=fee + premium + entrance + share, notes=notes)

    def calculate(self, data: CalculateIn, user: User) -> FeeBreakdown:
        society_id = resolve_create_society_id(user, data.society_id)
        return self._fees(society_id, data.transfer_type, data.consideration)

    # ── lookups ──────────────────────────────────────────────────────────────

    def _flat(self, flat_id: UUID, society_id: UUID) -> Flat:
        flat = (self.db.query(Flat).options(joinedload(Flat.wing)).join(Wing, Flat.wing_id == Wing.id)
                .filter(Flat.id == flat_id, Wing.society_id == society_id).first())
        if not flat:
            raise HTTPException(404, "Flat not found")
        return flat

    def _get(self, app_id: UUID, user: User) -> TransferApplication:
        a = (self.db.query(TransferApplication)
             .options(joinedload(TransferApplication.flat).joinedload(Flat.wing)).filter(TransferApplication.id == app_id).first())
        if not a or (user.society_id is not None and a.society_id != user.society_id):
            raise HTTPException(404, "Transfer application not found")
        return a

    def _dues(self, society_id: UUID, flat_id: UUID) -> Decimal:
        return _q(CertificateService(self.db).dues_of(society_id, flat_id))

    def _event(self, a: TransferApplication, event: str, on: date, user: User, note: Optional[str] = None) -> None:
        self.db.add(TransferEvent(application_id=a.id, event=event, happened_on=on, note=note, by_user_id=user.id))

    def _next_number(self, society_id: UUID, today: date) -> str:
        stem = f"TRF/{financial_year(today)}/"
        taken = (self.db.query(TransferApplication.application_number)
                 .filter(TransferApplication.society_id == society_id,
                         TransferApplication.application_number.like(f"{stem}%")).all())
        top = max((int(n[0].rsplit("/", 1)[1]) for n in taken), default=0)
        return f"{stem}{top + 1:04d}"

    @staticmethod
    def _fee_total(a: TransferApplication) -> Decimal:
        return _q(a.transfer_fee_amount) + _q(a.premium_amount) + _q(a.entrance_fee_amount) + _q(a.share_fee_amount)

    def _blockers(self, a: TransferApplication, dues_now: Decimal) -> List[str]:
        """What still stops the committee from approving."""
        if a.status != "applied":
            return []
        out = []
        pending = [i.label for i in a.checklist if i.required and not i.done]
        if pending:
            out.append(f"{len(pending)} required document(s) not yet received")
        if self._fee_total(a) > 0 and a.fees_paid_on is None:
            out.append("Transfer fees not yet received")
        if dues_now > 0:
            out.append(f"The flat owes Rs. {dues_now:,.2f} in dues")
        return out

    # ── output ───────────────────────────────────────────────────────────────

    def _out(self, a: TransferApplication) -> ApplicationOut:
        dues_now = self._dues(a.society_id, a.flat_id) if a.status in OPEN_STATUSES else _q(a.dues_at_application)
        fees = FeeBreakdown(transfer_fee=_q(a.transfer_fee_amount), premium=_q(a.premium_amount),
                            entrance_fee=_q(a.entrance_fee_amount), share_fee=_q(a.share_fee_amount),
                            total=self._fee_total(a), notes=[])
        return ApplicationOut(
            id=a.id, created_at=a.created_at, updated_at=a.updated_at, is_active=a.is_active,
            society_id=a.society_id, flat_id=a.flat_id, flat_label=_label(a.flat), application_number=a.application_number,
            transfer_type=a.transfer_type, type_label=TRANSFER_TYPE_LABELS[a.transfer_type], status=a.status,
            status_label=STATUS_LABELS[a.status], transferor_name=a.transferor_name, transferee_name=a.transferee_name,
            transferee_phone=a.transferee_phone, transferee_email=a.transferee_email, heir_relationship=a.heir_relationship,
            consideration=a.consideration, agreement_date=a.agreement_date, applied_on=a.applied_on, fees=fees,
            fees_paid_on=a.fees_paid_on, fees_reference=a.fees_reference, dues_at_application=_q(a.dues_at_application),
            dues_now=dues_now, dues_override_reason=a.dues_override_reason, approved_on=a.approved_on,
            approval_reference=a.approval_reference, decision_note=a.decision_note, noc_number=a.noc_number,
            no_dues_number=a.no_dues_number, completed_on=a.completed_on, share_certificate_id=a.share_certificate_id,
            remarks=a.remarks,
            checklist=[ChecklistItemOut.model_validate(i) for i in a.checklist],
            events=[EventOut.model_validate(e) for e in a.events],
            blockers=self._blockers(a, dues_now))

    def get(self, app_id: UUID, user: User) -> ApplicationOut:
        return self._out(self._get(app_id, user))

    def list(self, society_id: UUID, user: User, status: Optional[str] = None, q: Optional[str] = None) -> List[ApplicationRow]:
        assert_society_access(user, society_id)
        query = (self.db.query(TransferApplication).options(joinedload(TransferApplication.flat).joinedload(Flat.wing))
                 .filter(TransferApplication.society_id == society_id))
        if status:
            query = query.filter(TransferApplication.status == status)
        rows = query.order_by(TransferApplication.applied_on.desc(), TransferApplication.application_number.desc()).all()
        needle = (q or "").strip().lower()
        out = []
        for a in rows:
            if needle and not any(needle in (v or "").lower() for v in (
                    a.application_number, a.transferor_name, a.transferee_name, _label(a.flat), a.noc_number)):
                continue
            out.append(ApplicationRow(
                id=a.id, application_number=a.application_number, flat_label=_label(a.flat),
                transfer_type=a.transfer_type, type_label=TRANSFER_TYPE_LABELS[a.transfer_type], status=a.status,
                status_label=STATUS_LABELS[a.status], transferor_name=a.transferor_name,
                transferee_name=a.transferee_name, applied_on=a.applied_on, total_fees=self._fee_total(a),
                fees_paid=a.fees_paid_on is not None, checklist_done=sum(1 for i in a.checklist if i.done),
                checklist_total=len(a.checklist), noc_number=a.noc_number, completed_on=a.completed_on))
        return out

    # ── workflow ─────────────────────────────────────────────────────────────

    def create(self, data: ApplicationCreate, user: User, request=None) -> ApplicationOut:
        society_id = resolve_create_society_id(user, data.society_id)
        flat = self._flat(data.flat_id, society_id)
        if (self.db.query(TransferApplication)
                .filter(TransferApplication.flat_id == flat.id, TransferApplication.status.in_(OPEN_STATUSES)).first()):
            raise HTTPException(409, f"Flat {_label(flat)} already has a transfer in progress")
        today = date.today()
        applied_on = data.applied_on or today
        fees = self._fees(society_id, data.transfer_type, data.consideration)
        a = TransferApplication(
            society_id=society_id, flat_id=flat.id, application_number=self._next_number(society_id, applied_on),
            transfer_type=data.transfer_type, status="applied", applied_on=applied_on, created_by=user.id,
            transferor_name=data.transferor_name, transferee_name=data.transferee_name,
            transferee_phone=data.transferee_phone, transferee_email=data.transferee_email,
            heir_relationship=data.heir_relationship, consideration=data.consideration,
            agreement_date=data.agreement_date, remarks=data.remarks,
            transfer_fee_amount=fees.transfer_fee, premium_amount=fees.premium, entrance_fee_amount=fees.entrance_fee,
            share_fee_amount=fees.share_fee, dues_at_application=self._dues(society_id, flat.id))
        for pos, (code, label, required) in enumerate(standard_checklist(data.transfer_type), start=1):
            a.checklist.append(TransferChecklistItem(position=pos, code=code, label=label, required=required))
        self.db.add(a)
        try:
            self.db.flush()
        except IntegrityError:                # two applications for the same flat at once, or the same number
            self.db.rollback()
            raise HTTPException(409, "Another transfer was started at the same moment; please try again")
        self._event(a, "applied", applied_on, user, f"{data.transferor_name} to {data.transferee_name}")
        self._audit(AuditAction.CREATE, a, user, request,
                    new_values={"application": a.application_number, "flat": _label(flat), "type": a.transfer_type})
        self.db.commit()
        return self._out(self._get(a.id, user))

    def _open(self, a: TransferApplication, statuses=("applied",)) -> None:
        if a.status not in statuses:
            raise HTTPException(409, f"This application is already {STATUS_LABELS[a.status].lower()}")

    def update(self, app_id: UUID, data: ApplicationUpdate, user: User, request=None) -> ApplicationOut:
        a = self._get(app_id, user)
        self._open(a)
        patch = {k: getattr(data, k) for k in data.model_fields_set}
        for required in ("transferor_name", "transferee_name"):
            if required in patch and patch[required] is None:
                patch.pop(required)
        if a.transfer_type == "sale" and "consideration" in patch and patch["consideration"] is None:
            raise HTTPException(422, "A sale needs the consideration (sale price)")
        for k, v in patch.items():
            setattr(a, k, v)
        if "consideration" in patch and a.fees_paid_on is None:     # fees follow the price until they are received
            fees = self._fees(a.society_id, a.transfer_type, a.consideration)
            a.premium_amount = fees.premium
        self._audit(AuditAction.UPDATE, a, user, request, new_values={k: str(v) for k, v in patch.items()})
        self.db.commit()
        return self._out(self._get(a.id, user))

    def set_checklist(self, app_id: UUID, item_id: UUID, data: ChecklistSet, user: User, request=None) -> ApplicationOut:
        a = self._get(app_id, user)
        self._open(a, ("applied", "approved"))
        item = next((i for i in a.checklist if i.id == item_id), None)
        if item is None:
            raise HTTPException(404, "Checklist item not found")
        item.done = data.done
        item.done_on = (data.done_on or date.today()) if data.done else None
        item.note = data.note
        self._event(a, "document_received" if data.done else "document_unmarked", date.today(), user, item.label)
        self._audit(AuditAction.UPDATE, a, user, request, new_values={"checklist": item.code, "done": data.done})
        self.db.commit()
        return self._out(self._get(a.id, user))

    def record_fees(self, app_id: UUID, data: FeesPaid, user: User, request=None) -> ApplicationOut:
        a = self._get(app_id, user)
        self._open(a)
        if data.paid_on < a.applied_on:
            raise HTTPException(422, "The fees cannot be received before the application date")
        a.fees_paid_on, a.fees_reference = data.paid_on, data.reference
        self._event(a, "fees_received", data.paid_on, user,
                    f"Rs. {self._fee_total(a):,.2f}" + (f" ({data.reference})" if data.reference else ""))
        self._audit(AuditAction.UPDATE, a, user, request, new_values={"fees_paid_on": str(data.paid_on)})
        self.db.commit()
        return self._out(self._get(a.id, user))

    def approve(self, app_id: UUID, data: Approve, user: User, request=None) -> ApplicationOut:
        a = self._get(app_id, user)
        self._open(a)
        if data.approved_on < a.applied_on:
            raise HTTPException(422, "The approval cannot be dated before the application")
        dues_now = self._dues(a.society_id, a.flat_id)
        blockers = self._blockers(a, dues_now)
        if dues_now > 0 and data.dues_override_reason:
            blockers = [b for b in blockers if not b.startswith("The flat owes")]
            a.dues_override_reason = data.dues_override_reason
        if blockers:
            raise HTTPException(409, "Cannot approve yet: " + "; ".join(blockers))
        a.status, a.approved_on, a.approval_reference = "approved", data.approved_on, data.approval_reference
        a.decision_note, a.decided_by = data.note, user.id
        self._event(a, "approved", data.approved_on, user, data.approval_reference)
        self._audit(AuditAction.APPROVE, a, user, request, new_values={"reference": data.approval_reference})
        self.db.commit()
        return self._out(self._get(a.id, user))

    def reject(self, app_id: UUID, reason: str, user: User, request=None) -> ApplicationOut:
        return self._end(app_id, "rejected", reason, user, request, AuditAction.REJECT)

    def withdraw(self, app_id: UUID, reason: str, user: User, request=None) -> ApplicationOut:
        return self._end(app_id, "withdrawn", reason, user, request, AuditAction.UPDATE)

    def _end(self, app_id, status, reason, user, request, action) -> ApplicationOut:
        a = self._get(app_id, user)
        self._open(a, ("applied", "approved"))
        if a.noc_number:
            raise HTTPException(409, f"NOC {a.noc_number} has been issued; complete the transfer instead")
        a.status, a.decision_note, a.decided_by = status, reason, user.id
        self._event(a, status, date.today(), user, reason)
        self._audit(action, a, user, request, new_values={"status": status, "reason": reason})
        self.db.commit()
        return self._out(self._get(a.id, user))

    def issue_noc(self, app_id: UUID, data: NocIssue, user: User, request=None) -> ApplicationOut:
        """Issue the NOC (and, when asked, the no-dues certificate) through the certificates module, so the numbers,
        the PDF and the dues check are the same as for any other certificate."""
        a = self._get(app_id, user)
        self._open(a, ("approved",))
        if a.noc_number:
            raise HTTPException(409, f"NOC {a.noc_number} has already been issued")
        certs = CertificateService(self.db)
        override = bool(a.dues_override_reason)

        def issue(kind: str):
            req = certs.create(a.society_id, {
                "kind": kind, "flat_id": a.flat_id, "applicant_name": a.transferor_name,
                "purpose": f"{TRANSFER_TYPE_LABELS[a.transfer_type]} of the flat to {a.transferee_name} "
                           f"({a.application_number})", "party_name": a.transferee_name}, user)
            try:
                return certs.decide(req.id, user, True, f"Transfer {a.application_number}", override)
            except HTTPException:                 # do not leave a pending request behind
                certs.cancel(req.id, user)
                raise

        a.noc_request_id = None
        noc = issue("noc_sale")
        a.noc_request_id, a.noc_number = noc.id, noc.certificate_no
        self._event(a, "noc_issued", date.today(), user, noc.certificate_no)
        if data.also_no_dues:
            nd = issue("no_dues")
            a.no_dues_number = nd.certificate_no
            self._event(a, "no_dues_issued", date.today(), user, nd.certificate_no)
        self._audit(AuditAction.UPDATE, a, user, request, new_values={"noc": a.noc_number, "no_dues": a.no_dues_number})
        self.db.commit()
        return self._out(self._get(a.id, user))

    def complete(self, app_id: UUID, data: Complete, user: User, request=None) -> ApplicationOut:
        """Close the transfer. A sale needs its NOC. With a share certificate given, the flat's certificate in force
        is closed and the new member's issued in the same step, so the register and the application cannot disagree."""
        a = self._get(app_id, user)
        self._open(a, ("approved",))
        if a.transfer_type == "sale" and not a.noc_number:
            raise HTTPException(409, "Issue the NOC before completing a sale")
        if data.completed_on < a.approved_on:
            raise HTTPException(422, "The transfer cannot be completed before it was approved")
        if data.share_certificate is not None:
            live = (self.db.query(ShareCertificate)
                    .filter(ShareCertificate.flat_id == a.flat_id, ShareCertificate.status == "issued").all())
            if len(live) != 1:
                raise HTTPException(409, "The flat has no single share certificate in force to transfer"
                                    if not live else "The flat has more than one share certificate in force; "
                                                     "transfer them from the Share Register")
            new = ShareService(self.db).transfer(live[0].id, data.share_certificate, user, request, commit=False)
            a.share_certificate_id = new.id
            self._event(a, "share_certificate_transferred", data.completed_on, user,
                        f"Certificate {live[0].certificate_number} to {new.certificate_number}")
        a.status, a.completed_on = "completed", data.completed_on
        self._event(a, "completed", data.completed_on, user)
        self._audit(AuditAction.UPDATE, a, user, request, new_values={"status": "completed"})
        self.db.commit()
        return self._out(self._get(a.id, user))
