"""Posting of the developer maintenance advance to the society's books.

All vouchers go through AccountsService.build_voucher (balanced lines, open financial year, numbering per type and
year) — this module has no accounting engine of its own. Every line carries the flat and the flat's sub-ledger account
under the control ledger; `DeveloperAdvanceMovement` records the same event with the full set of dimensions.

Corrections are mirror vouchers (reversal_of_id) — a posted voucher is never edited or deleted.
"""
from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.flat import Flat
from app.models.user import User
from app.modules.accounts.models.accounts import Account, Voucher, VoucherEntry
from app.modules.accounts.services.accounts_service import AccountsService, Line, fiscal_year, live_posting
from app.modules.accounts.services.entities import AccountingEntityService
from app.modules.developer_advance.models.developer_advance import (
    DeveloperAdvanceMovement, DeveloperAdvanceRecord,
)
from app.modules.developer_advance.services.common import ZERO, money

KEY_RECOVERABLE = "developer_advance_recoverable"
KEY_LIABILITY = "resident_advance_liability"
KEY_UNAPPLIED = "developer_recovery_unapplied"

# Voucher sources of this module (used to recognise its vouchers in registers and reports)
SRC_OPENING = "developer_advance_opening"
SRC_ADJUSTMENT = "developer_advance_adjustment"
SRC_RECOVERY = "developer_recovery"
SRC_RECOVERY_ALLOCATION = "developer_recovery_allocation"
SRC_SETTLEMENT = "developer_settlement"
SRC_REVERSAL = "developer_advance_reversal"
SOURCES = (SRC_OPENING, SRC_ADJUSTMENT, SRC_RECOVERY, SRC_RECOVERY_ALLOCATION, SRC_SETTLEMENT, SRC_REVERSAL)


class AdvanceLedger:

    def __init__(self, db: Session, accounts: Optional[AccountsService] = None):
        self.db = db
        self.accounts = accounts or AccountsService(db)
        self.entities = AccountingEntityService(db)

    # ── ledgers and sub-ledgers ───────────────────────────────────────────────

    def recoverable(self, society_id: UUID) -> Account:
        return self.accounts.system_account(society_id, KEY_RECOVERABLE)

    def liability(self, society_id: UUID) -> Account:
        return self.accounts.system_account(society_id, KEY_LIABILITY)

    def unapplied(self, society_id: UUID) -> Account:
        return self.accounts.system_account(society_id, KEY_UNAPPLIED)

    def rec_line(self, flat: Flat, society_id: UUID, *, debit=ZERO, credit=ZERO, narration=None) -> Line:
        control = self.recoverable(society_id)
        ea = self.entities.ensure_flat_subledger(flat, control, "DEVREC", AccountingEntityService.DEVREC_PREFIX)
        return Line(control, debit=debit, credit=credit, flat_id=flat.id, entity_account_id=ea.id, narration=narration)

    def liab_line(self, flat: Flat, society_id: UUID, *, debit=ZERO, credit=ZERO, narration=None) -> Line:
        control = self.liability(society_id)
        ea = self.entities.ensure_flat_subledger(flat, control, "DEVADV", AccountingEntityService.DEVADV_PREFIX)
        return Line(control, debit=debit, credit=credit, flat_id=flat.id, entity_account_id=ea.id, narration=narration)

    def dues_line(self, flat: Flat, society_id: UUID, *, debit=ZERO, credit=ZERO, narration=None) -> Line:
        control = self.accounts.system_account(society_id, "members_dues")
        ea = self.entities.ensure_flat_member(flat, control)
        return Line(control, debit=debit, credit=credit, flat_id=flat.id, entity_account_id=ea.id, narration=narration)

    # ── posting ───────────────────────────────────────────────────────────────

    def post(self, society_id: UUID, voucher_type: str, on: date, lines: List[Line], *, narration: str,
             reference: Optional[str], source_type: str, source_id: UUID, user: Optional[User],
             shift_if_closed: bool = False) -> Voucher:
        """One voucher. With `shift_if_closed` a document dated in a closed year is posted on the first day of the next
        open year (as the bill postings do); otherwise a closed year is refused."""
        d = on
        if shift_if_closed:
            d = self.accounts.open_posting_date(society_id, on)
            if d != on:
                narration = f"{narration} (dated {on:%d %b %Y}; FY {fiscal_year(on)} books closed)"
        return self.accounts.build_voucher(society_id, voucher_type, d, lines, narration=narration, reference=reference,
                                           source_type=source_type, source_id=source_id, user=user)

    def move(self, record: DeveloperAdvanceRecord, voucher: Voucher, txn_type: str, *, liability=ZERO,
             recoverable=ZERO, bill_id=None, source_type=None, source_id=None, reference=None,
             user: Optional[User] = None) -> DeveloperAdvanceMovement:
        """The sub-ledger row for an event: `liability` is the movement of the resident-advance liability (credit +),
        `recoverable` that of the developer recoverable (debit +)."""
        mv = DeveloperAdvanceMovement(
            society_id=record.society_id, flat_id=record.flat_id, wing_id=record.wing_id, resident_id=record.resident_id,
            developer_id=record.developer_id, advance_id=record.id, batch_id=record.batch_id, bill_id=bill_id,
            voucher_id=voucher.id, txn_type=txn_type, txn_date=voucher.voucher_date, fiscal_year=voucher.fiscal_year,
            resident_liability=money(liability), developer_recoverable=money(recoverable),
            source_type=source_type, source_id=source_id, reference=reference or voucher.voucher_number,
            created_by=user.id if user else None)
        self.db.add(mv)
        return mv

    def mirror(self, original: Voucher, reason: str, user: Optional[User], *, on: Optional[date] = None,
               only_flat_ids=None, mark_original: bool = True) -> Voucher:
        """The reversal voucher of `original`: every line with debit and credit swapped, flat and sub-ledger kept. With
        `only_flat_ids`, only those flats' lines and the bank/other lines are not repeated — use for a partial reversal
        by passing explicit lines instead (see reverse_lines)."""
        lines = [Line(e.account, debit=money(e.credit), credit=money(e.debit), flat_id=e.flat_id, vendor_id=e.vendor_id,
                      entity_account_id=e.entity_account_id, narration=e.narration) for e in original.entries]
        return self._post_reversal(original, lines, reason, user, on, mark_original)

    def reverse_lines(self, original: Voucher, lines: List[Line], reason: str, user: Optional[User],
                      on: Optional[date] = None) -> Voucher:
        """A reversal voucher of part of `original` (e.g. one advance record of a batch voucher)."""
        return self._post_reversal(original, lines, reason, user, on, mark_original=False)

    def _post_reversal(self, original: Voucher, lines: List[Line], reason: str, user, on, mark_original: bool) -> Voucher:
        from app.utils.local_time import society_today
        d = on or society_today(self.db, original.society_id)
        d = self.accounts.open_posting_date(original.society_id, max(d, original.voucher_date))
        rev = self.accounts.build_voucher(
            original.society_id, "journal", d, lines,
            narration=f"Reversal of {original.voucher_number}: {reason}", reference=original.voucher_number,
            source_type=SRC_REVERSAL, source_id=original.source_id, reversal_of_id=original.id, user=user)
        if mark_original:
            original.reversed_at = datetime.utcnow()
        return rev

    # ── balances (General Ledger side) ────────────────────────────────────────

    def gl_balance(self, society_id: UUID, key: str, as_of: Optional[date] = None, flat_id: Optional[UUID] = None):
        """Signed (Dr +) General Ledger balance of a control ledger, from the vouchers; per flat when `flat_id`."""
        acc = self.accounts.system_account(society_id, key)
        if flat_id:
            return self.accounts._movements(society_id, upto=as_of, group_by=VoucherEntry.account_id,
                                            account_id=acc.id, flat_id=flat_id).get(acc.id, ZERO)
        return self.accounts.balances(society_id, as_of).get(acc.id, ZERO)
