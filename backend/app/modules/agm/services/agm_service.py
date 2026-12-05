import math
from datetime import date, timedelta
from decimal import Decimal
from typing import List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.tenant_scope import assert_society_access, resolve_create_society_id
from app.models.audit_log import AuditAction
from app.models.flat import Flat
from app.models.society import Society
from app.models.user import User
from app.models.wing import Wing
from app.modules.agm.models.agm import (
    DISPATCH_LABELS, FlatAttendance, MeetingNotice, MeetingProxy, MeetingRules, NoticeDispatch,
)
from app.modules.agm.schemas.agm import (
    AckIn, AttendanceIn, AttendanceRow, DispatchIn, DispatchRow, NoticeDraft, NoticeDraftIn, NoticeOut, ProxyIn, ProxyOut, QuorumOut,
    RulesIn, RulesOut,
)
from app.modules.agm.services.notice_pdf import generate_notice_pdf
from app.modules.governance.models.governance import Meeting
from app.services.audit_service import AuditService

# Used only until a society saves rules from its own bye-laws (the API says so).
DEFAULTS = dict(notice_days_general=14, notice_days_committee=3, quorum_percent=Decimal("25.00"), quorum_minimum=1,
                adjourned_waives_quorum=True, max_proxies_per_holder=1)

STANDARD_AGM_ITEMS = (
    "To read and confirm the minutes of the previous General Meeting.",
    "To receive, consider and adopt the Annual Report and the audited statement of accounts for the year, with the "
    "Auditor's report.",
    "To consider the budget and the maintenance charges for the coming year.",
    "To appoint the statutory auditor for the coming year and fix the remuneration.",
    "To transact any other business with the permission of the Chair.",
)
GENERAL_TYPES = ("agm", "sgm")
TYPE_NAMES = {"agm": "Annual General Meeting", "sgm": "Special General Meeting", "committee": "Managing Committee Meeting",
              "other": "Meeting"}


def _label(f: Flat) -> str:
    return f"{f.wing.name if f.wing else ''} {f.flat_number}".strip()


class AgmService:
    def __init__(self, db: Session):
        self.db = db

    def _audit(self, action, obj, user, request=None, **kw):
        AuditService.log(db=self.db, action=action, module="agm", entity_id=str(obj.id), entity_type=type(obj).__name__,
                         user=user, request=request, **kw)

    # ── lookups ──────────────────────────────────────────────────────────────

    def _meeting(self, meeting_id: UUID, user: User) -> Meeting:
        m = self.db.query(Meeting).filter(Meeting.id == meeting_id, Meeting.is_active == True).first()  # noqa: E712
        if m is None:
            raise HTTPException(404, "Meeting not found")
        assert_society_access(user, m.society_id)
        return m

    def _flats(self, society_id: UUID) -> List[Flat]:
        return (self.db.query(Flat).options(joinedload(Flat.wing)).join(Wing, Flat.wing_id == Wing.id)
                .filter(Wing.society_id == society_id, Flat.is_active == True)  # noqa: E712
                .order_by(Wing.name, Flat.flat_number).all())

    def _flat(self, flat_id: UUID, society_id: UUID) -> Flat:
        f = (self.db.query(Flat).options(joinedload(Flat.wing)).join(Wing, Flat.wing_id == Wing.id)
             .filter(Flat.id == flat_id, Wing.society_id == society_id).first())
        if not f:
            raise HTTPException(404, "Flat not found")
        return f

    # ── rules ────────────────────────────────────────────────────────────────

    def _rules_row(self, society_id: UUID) -> Optional[MeetingRules]:
        return self.db.query(MeetingRules).filter(MeetingRules.society_id == society_id).first()

    def rules(self, society_id: UUID, user: User) -> RulesOut:
        assert_society_access(user, society_id)
        return self._rules_out(society_id)

    def _rules_out(self, society_id: UUID) -> RulesOut:
        r = self._rules_row(society_id)
        src = r if r else type("D", (), DEFAULTS)()
        return RulesOut(society_id=society_id, notice_days_general=src.notice_days_general,
                        notice_days_committee=src.notice_days_committee, quorum_percent=src.quorum_percent,
                        quorum_minimum=src.quorum_minimum, adjourned_waives_quorum=src.adjourned_waives_quorum,
                        max_proxies_per_holder=src.max_proxies_per_holder, is_default=r is None)

    def put_rules(self, data: RulesIn, user: User, request=None) -> RulesOut:
        society_id = resolve_create_society_id(user, data.society_id)
        r = self._rules_row(society_id)
        if r is None:
            r = MeetingRules(society_id=society_id)
            self.db.add(r)
        for k in DEFAULTS:
            setattr(r, k, getattr(data, k))
        r.updated_by = user.id
        self.db.flush()
        self._audit(AuditAction.UPDATE, r, user, request, new_values=data.model_dump(mode="json", exclude={"society_id"}))
        self.db.commit()
        return self._rules_out(society_id)

    # ── notice generator ─────────────────────────────────────────────────────

    def _agenda_lines(self, m: Meeting, data: NoticeDraftIn) -> List[str]:
        own = [l.strip(" -*•\t") for l in (m.agenda or "").splitlines()]
        own = [l for l in own if l]
        items = list(STANDARD_AGM_ITEMS[:-1]) if (m.meeting_type == "agm" and data.standard_items) else []
        tail = [STANDARD_AGM_ITEMS[-1]] if (m.meeting_type == "agm" and data.standard_items) else []
        return items + own + data.extra_items + tail

    def draft_notice(self, meeting_id: UUID, data: NoticeDraftIn, user: User) -> NoticeDraft:
        m = self._meeting(meeting_id, user)
        society = self.db.query(Society).filter(Society.id == m.society_id).first()
        rules = self._rules_out(m.society_id)
        required = rules.notice_days_general if m.meeting_type in GENERAL_TYPES else rules.notice_days_committee
        notice_date = data.notice_date or date.today()
        given = (m.meeting_date - notice_date).days
        agenda = self._agenda_lines(m, data)
        when = f"{m.meeting_date:%A, %d %B %Y}" + (f" at {m.start_time:%I:%M %p}".replace(" 0", " ") if m.start_time else "")
        name = society.name if society else "the Society"
        kind = TYPE_NAMES.get(m.meeting_type, "Meeting")
        lines = [
            f"{name}", "",
            f"NOTICE OF {kind.upper()}", "",
            f"Date of notice: {notice_date:%d %B %Y}", "",
            f"Notice is hereby given that the {kind} of {name} will be held on {when}"
            + (f" at {m.venue}" if m.venue else "") + ", to transact the following business:", "",
        ]
        lines += [f"{i}. {a}" for i, a in enumerate(agenda, 1)] or ["(Agenda to be added)"]
        if m.meeting_type in GENERAL_TYPES and rules.adjourned_waives_quorum:
            lines += ["", "If the quorum is not present within half an hour of the appointed time, the meeting shall stand "
                          "adjourned and will be held at the same place on the same day, when the business will be "
                          "transacted whether or not there is a quorum."]
        if m.meeting_type in GENERAL_TYPES:
            lines += ["", "A member who cannot attend may appoint a proxy by a written authority lodged with the Secretary "
                          "before the meeting. Members are requested to clear their dues before the meeting."]
        lines += ["", "By order of the Managing Committee,", "", data.signed_by or "Secretary",
                  data.designation or ("" if data.signed_by else "")]
        warnings: List[str] = []
        latest = m.meeting_date - timedelta(days=required)
        if given < required:
            warnings.append(f"Only {max(given, 0)} day(s) of notice: {required} are required. "
                            f"Issue it by {latest:%d %B %Y} or move the meeting.")
        if not agenda:
            warnings.append("The agenda is empty.")
        if not m.venue:
            warnings.append("The venue is not set on the meeting.")
        if m.start_time is None:
            warnings.append("The start time is not set on the meeting.")
        if rules.is_default:
            warnings.append("Notice days and quorum are the app's defaults: set them from your bye-laws first.")
        return NoticeDraft(meeting_id=m.id, notice_date=notice_date, subject=f"Notice of {kind}: {m.title}",
                           agenda=agenda, body="\n".join(lines).rstrip() + "\n", required_days=required, days_given=given,
                           compliant=given >= required, latest_notice_date=latest, warnings=warnings)

    def issue_notice(self, meeting_id: UUID, data: NoticeDraftIn, user: User, request=None) -> NoticeOut:
        m = self._meeting(meeting_id, user)
        if m.status != "scheduled":
            raise HTTPException(409, f"This meeting is {m.status}; a notice can only be issued for a scheduled one")
        draft = self.draft_notice(meeting_id, data, user)
        if draft.notice_date > m.meeting_date:
            raise HTTPException(422, "The notice cannot be dated after the meeting")
        rev = (self.db.query(MeetingNotice).filter(MeetingNotice.meeting_id == m.id).count()) + 1
        n = MeetingNotice(society_id=m.society_id, meeting_id=m.id, notice_date=draft.notice_date, revision=rev,
                          body=draft.body, signed_by=data.signed_by, designation=data.designation, issued_by=user.id)
        self.db.add(n)
        self.db.flush()
        self._audit(AuditAction.CREATE, n, user, request,
                    new_values={"meeting": m.title, "revision": rev, "notice_date": str(draft.notice_date)})
        self.db.commit()
        return self._notice_out(n)

    # ── dispatch tracker ─────────────────────────────────────────────────────

    def _notice(self, notice_id: UUID, user: User) -> MeetingNotice:
        n = self.db.query(MeetingNotice).filter(MeetingNotice.id == notice_id).first()
        if n is None:
            raise HTTPException(404, "Notice not found")
        assert_society_access(user, n.society_id)
        return n

    def _notice_out(self, n: MeetingNotice) -> NoticeOut:
        m = self.db.query(Meeting).filter(Meeting.id == n.meeting_id).first()
        required = (self._rules_out(n.society_id).notice_days_general if m.meeting_type in GENERAL_TYPES
                    else self._rules_out(n.society_id).notice_days_committee)
        by_flat = {d.flat_id: d for d in n.dispatches}
        rows, late = [], 0
        for f in self._flats(n.society_id):
            d = by_flat.get(f.id)
            on_time = None if d is None else (m.meeting_date - d.dispatched_on).days >= required
            if on_time is False:
                late += 1
            rows.append(DispatchRow(flat_id=f.id, flat_label=_label(f), served=d is not None,
                                    mode=d.mode if d else None, mode_label=DISPATCH_LABELS.get(d.mode) if d else None,
                                    dispatched_on=d.dispatched_on if d else None,
                                    acknowledged_on=d.acknowledged_on if d else None, on_time=on_time,
                                    remarks=d.remarks if d else None))
        return NoticeOut(id=n.id, meeting_id=n.meeting_id, revision=n.revision, notice_date=n.notice_date, body=n.body,
                         signed_by=n.signed_by, designation=n.designation, members=len(rows),
                         served=sum(1 for r in rows if r.served), acknowledged=sum(1 for r in rows if r.acknowledged_on),
                         late=late, rows=rows)

    def list_notices(self, meeting_id: UUID, user: User) -> List[NoticeOut]:
        m = self._meeting(meeting_id, user)
        rows = (self.db.query(MeetingNotice).filter(MeetingNotice.meeting_id == m.id)
                .order_by(MeetingNotice.revision).all())
        return [self._notice_out(n) for n in rows]

    def get_notice(self, notice_id: UUID, user: User) -> NoticeOut:
        return self._notice_out(self._notice(notice_id, user))

    def notice_pdf(self, notice_id: UUID, user: User):
        n = self._notice(notice_id, user)
        society = self.db.query(Society).filter(Society.id == n.society_id).first()
        suffix = "" if n.revision == 1 else f"-rev{n.revision}"
        return generate_notice_pdf(n, society), f"notice-{n.notice_date:%Y-%m-%d}{suffix}"

    def dispatch(self, notice_id: UUID, data: DispatchIn, user: User, request=None) -> NoticeOut:
        n = self._notice(notice_id, user)
        if data.dispatched_on < n.notice_date:
            raise HTTPException(422, "A notice cannot be served before the date it bears")
        flats = self._flats(n.society_id)
        by_id = {f.id: f for f in flats}
        served = {d.flat_id for d in n.dispatches}
        if data.flat_ids is None:
            targets = [f.id for f in flats if f.id not in served]
        else:
            unknown = [i for i in data.flat_ids if i not in by_id]
            if unknown:
                raise HTTPException(404, "A flat is not in this society")
            targets = list(dict.fromkeys(data.flat_ids))
        for fid in targets:
            existing = next((d for d in n.dispatches if d.flat_id == fid), None)
            if existing:
                existing.mode, existing.dispatched_on, existing.remarks = data.mode, data.dispatched_on, data.remarks
            else:
                n.dispatches.append(NoticeDispatch(flat_id=fid, mode=data.mode, dispatched_on=data.dispatched_on,
                                                   remarks=data.remarks))
        self._audit(AuditAction.UPDATE, n, user, request, new_values={"served": len(targets), "mode": data.mode})
        self.db.commit()
        self.db.refresh(n)
        return self._notice_out(n)

    def acknowledge(self, notice_id: UUID, flat_id: UUID, data: AckIn, user: User, request=None) -> NoticeOut:
        n = self._notice(notice_id, user)
        d = next((x for x in n.dispatches if x.flat_id == flat_id), None)
        if d is None:
            raise HTTPException(404, "That flat has not been served this notice")
        if data.acknowledged_on < d.dispatched_on:
            raise HTTPException(422, "The acknowledgement cannot be before the notice was served")
        d.acknowledged_on = data.acknowledged_on
        self._audit(AuditAction.UPDATE, n, user, request, new_values={"acknowledged": str(flat_id)})
        self.db.commit()
        self.db.refresh(n)
        return self._notice_out(n)

    # ── proxies ──────────────────────────────────────────────────────────────

    def _proxy_out(self, p: MeetingProxy, labels: dict) -> ProxyOut:
        return ProxyOut(id=p.id, flat_id=p.flat_id, flat_label=labels.get(p.flat_id, ""), given_by=p.given_by,
                        holder_name=p.holder_name, holder_flat_label=labels.get(p.holder_flat_id),
                        received_on=p.received_on, revoked=p.revoked, revoked_on=p.revoked_on, remarks=p.remarks)

    def _labels(self, society_id: UUID) -> dict:
        return {f.id: _label(f) for f in self._flats(society_id)}

    def add_proxy(self, meeting_id: UUID, data: ProxyIn, user: User, request=None) -> ProxyOut:
        m = self._meeting(meeting_id, user)
        if m.meeting_type not in GENERAL_TYPES:
            raise HTTPException(422, "Proxies are for general meetings (AGM / SGM)")
        if m.status == "cancelled":
            raise HTTPException(409, "This meeting is cancelled")
        self._flat(data.flat_id, m.society_id)
        if data.holder_flat_id:
            self._flat(data.holder_flat_id, m.society_id)
            if data.holder_flat_id == data.flat_id:
                raise HTTPException(422, "A member cannot be their own proxy")
        if data.received_on > m.meeting_date:
            raise HTTPException(422, "A proxy must be received on or before the meeting date")
        limit = self._rules_out(m.society_id).max_proxies_per_holder
        if data.holder_flat_id and limit:
            held = (self.db.query(MeetingProxy).filter(
                MeetingProxy.meeting_id == m.id, MeetingProxy.holder_flat_id == data.holder_flat_id,
                MeetingProxy.revoked == False).count())  # noqa: E712
            if held >= limit:
                raise HTTPException(409, f"A member can hold at most {limit} proxy(ies) for one meeting")
        if (self.db.query(MeetingProxy).filter(MeetingProxy.meeting_id == m.id, MeetingProxy.flat_id == data.flat_id,
                                               MeetingProxy.revoked == False).first()):  # noqa: E712
            raise HTTPException(409, "This flat already has a proxy for the meeting; revoke it first")
        p = MeetingProxy(society_id=m.society_id, meeting_id=m.id, flat_id=data.flat_id, given_by=data.given_by,
                         holder_name=data.holder_name, holder_flat_id=data.holder_flat_id, received_on=data.received_on,
                         remarks=data.remarks)
        self.db.add(p)
        try:
            self.db.flush()
        except IntegrityError:
            self.db.rollback()
            raise HTTPException(409, "This flat already has a proxy for the meeting; revoke it first")
        self._audit(AuditAction.CREATE, p, user, request, new_values={"flat": str(data.flat_id), "holder": data.holder_name})
        self.db.commit()
        return self._proxy_out(p, self._labels(m.society_id))

    def list_proxies(self, meeting_id: UUID, user: User) -> List[ProxyOut]:
        m = self._meeting(meeting_id, user)
        labels = self._labels(m.society_id)
        rows = self.db.query(MeetingProxy).filter(MeetingProxy.meeting_id == m.id).order_by(MeetingProxy.received_on).all()
        return [self._proxy_out(p, labels) for p in rows]

    def revoke_proxy(self, proxy_id: UUID, user: User, request=None) -> ProxyOut:
        p = self.db.query(MeetingProxy).filter(MeetingProxy.id == proxy_id).first()
        if p is None:
            raise HTTPException(404, "Proxy not found")
        assert_society_access(user, p.society_id)
        if p.revoked:
            raise HTTPException(409, "This proxy is already revoked")
        used = self.db.query(FlatAttendance).filter(FlatAttendance.proxy_id == p.id).first()
        if used:
            raise HTTPException(409, "This proxy is counted in the attendance; remove that entry first")
        p.revoked, p.revoked_on = True, date.today()
        self._audit(AuditAction.UPDATE, p, user, request, new_values={"revoked": True})
        self.db.commit()
        return self._proxy_out(p, self._labels(p.society_id))

    # ── attendance and quorum ────────────────────────────────────────────────

    def _general(self, meeting_id: UUID, user: User) -> Meeting:
        m = self._meeting(meeting_id, user)
        if m.meeting_type not in GENERAL_TYPES:
            raise HTTPException(422, "Quorum by flat applies to general meetings (AGM / SGM)")
        return m

    def set_attendance(self, meeting_id: UUID, data: AttendanceIn, user: User, request=None) -> QuorumOut:
        m = self._general(meeting_id, user)
        if m.status == "cancelled":
            raise HTTPException(409, "This meeting is cancelled")
        flat_ids = {f.id for f in self._flats(m.society_id)}
        proxies = {p.flat_id: p for p in self.db.query(MeetingProxy).filter(
            MeetingProxy.meeting_id == m.id, MeetingProxy.revoked == False).all()}  # noqa: E712
        rows = []
        for e in data.entries:
            if e.flat_id not in flat_ids:
                raise HTTPException(404, "A flat is not in this society")
            if e.mode == "proxy" and e.flat_id not in proxies:
                raise HTTPException(422, "That flat has no proxy on record for this meeting")
            rows.append(FlatAttendance(meeting_id=m.id, flat_id=e.flat_id, mode=e.mode,
                                       proxy_id=proxies[e.flat_id].id if e.mode == "proxy" else None))
        self.db.query(FlatAttendance).filter(FlatAttendance.meeting_id == m.id).delete()
        self.db.add_all(rows)
        self._audit(AuditAction.UPDATE, m, user, request, new_values={"attendance": len(rows)})
        self.db.commit()
        return self.quorum(meeting_id, user)

    def quorum(self, meeting_id: UUID, user: User) -> QuorumOut:
        m = self._general(meeting_id, user)
        rules = self._rules_out(m.society_id)
        flats = self._flats(m.society_id)
        members = len(flats)
        required = min(members, max(math.ceil(float(rules.quorum_percent) * members / 100), rules.quorum_minimum)) if members else 0
        att = self.db.query(FlatAttendance).filter(FlatAttendance.meeting_id == m.id).all()
        labels = {f.id: _label(f) for f in flats}
        s = sum(1 for a in att if a.mode == "self")
        p = sum(1 for a in att if a.mode == "proxy")
        present = s + p
        met = members > 0 and present >= required
        note = None
        if not met and m.meeting_type in GENERAL_TYPES:
            note = ("The quorum is not met. Under your rules the adjourned meeting may proceed without a quorum."
                    if rules.adjourned_waives_quorum else
                    "The quorum is not met, and your rules do not let the adjourned meeting proceed without one.")
        held = self.db.query(MeetingProxy).filter(MeetingProxy.meeting_id == m.id, MeetingProxy.revoked == False).count()  # noqa: E712
        return QuorumOut(meeting_id=m.id, members=members, quorum_percent=rules.quorum_percent,
                         quorum_minimum=rules.quorum_minimum, required=required, present_self=s, present_proxy=p,
                         present=present, met=met, shortfall=max(required - present, 0), proxies_held=held,
                         proxies_used=p, adjourned_note=note, is_default_rules=rules.is_default,
                         present_flats=sorted(labels.get(a.flat_id, "") for a in att),
                         entries=[AttendanceRow(flat_id=a.flat_id, flat_label=labels.get(a.flat_id, ""), mode=a.mode)
                                  for a in sorted(att, key=lambda a: labels.get(a.flat_id, ""))])
