"""
Bank reconciliation against the books — what a treasurer does every month with the bank statement in hand.

The books' bank ledger says what the society thinks is in the bank; the statement says what the bank thinks. They
differ by what is still on its way: cheques and transfers the society has paid that the bank has not yet debited, and
deposits it has recorded that the bank has not yet credited. Marking each line of the bank ledger with the day the
bank cleared it leaves the Bank Reconciliation Statement (BRS):

    Balance as per the books                          (the bank ledger, approved vouchers only)
    Add:   payments not yet cleared (cheques issued)  (credit lines the bank has not debited)
    Less:  deposits not yet cleared                   (debit lines the bank has not credited)
    ─────────────────────────────────────────────
    Balance as per the bank                           (what the statement shows on the day)

The opening balance is taken as cleared, except for the *opening uncleared items* recorded against it (BankOpeningItem):
cheques issued and deposits made before the books started in the app that the bank had not cleared by then. They are
listed, totalled, matched and cleared exactly like voucher lines. Only a bank ledger is reconciled — cash has no statement.

Statement rows (BankStatementEntry, imported from the bank's CSV, credits *and* debits) are matched to those lines by
amount and nearby date; confirming a match is what clears the line. A line that is a resident's online payment also
moves that payment from PENDING to RECONCILED (this is the one Bank Reconciliation; the older billing screen that only
matched online payments is gone).

The proof is the last step: the balance the bank's own statement shows (read from the imported PDF, or typed) must equal
"balance as per the bank" above. If it does not, the difference is the bank's own items the books do not have yet
(charges, interest, direct credits) -- which are recorded in the books from the statement row -- and whatever is left
after that is shown as unexplained, never hidden.
"""
import re
from datetime import date, datetime, timedelta
from app.utils.local_time import society_today
from decimal import Decimal
from typing import Dict, List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session, joinedload

from app.models.audit_log import AuditAction
from app.models.user import User
from app.modules.accounts.models.accounts import Account, Voucher, VoucherEntry
from app.modules.accounts.services.accounts_service import ZERO, AccountsService, money, signed_opening
from app.modules.billing.models.billing import (
    BankOpeningItem, BankStatementBalance, BankStatementEntry, BankStatementMatchStatus, OnlinePaymentSubmission,
    ReconciliationStatus,
)
from app.services.audit_service import AuditService

# A deposit reaches the bank within days; a cheque can be presented weeks after it was written.
CREDIT_WINDOW_BEFORE, CREDIT_WINDOW_AFTER = 10, 5
DEBIT_WINDOW_BEFORE, DEBIT_WINDOW_AFTER = 90, 5
# An automatic match is only made when the bank's own reference agrees, or when nothing else could be meant.
AUTO_WINDOW_DAYS = 3


def _squash(text: Optional[str]) -> str:
    """A reference without spaces, dashes or leading zeros: banks print cheque 123 as 000123 and a UTR in capitals."""
    return re.sub(r"[^a-z0-9]", "", (text or "").lower()).lstrip("0")


def _same_ref(a: Optional[str], b: Optional[str]) -> bool:
    return bool(_squash(a) and _squash(a) == _squash(b))


def _ref_agrees(row: BankStatementEntry, voucher_ref: Optional[str]) -> bool:
    """The bank's reference is the voucher's cheque / UTR number: the same number, or (for a transfer, where the bank
    prints the UTR inside the narration) a reference of six or more characters found in the bank's text."""
    if _same_ref(row.reference, voucher_ref):
        return True
    ref = _squash(voucher_ref)
    return len(ref) >= 6 and ref in _squash(f"{row.reference or ''}{row.description or ''}")


# Words that say nothing about who paid: how the money came, bank names and the receipt's own wording.
_NOT_A_NAME = {
    "received", "from", "wing", "vide", "bank", "transfer", "cheque", "account", "against", "bill", "maintenance",
    "payment", "paid", "online", "neft", "imps", "rtgs", "inward", "outward", "upi", "towards", "flat", "society",
    "limited", "cash", "deposit", "deposited", "clearing", "chq", "shri", "smt", "with", "this", "that", "their",
    "hdfc", "icici", "axis", "kotak", "sbin", "state", "india", "bharat", "union", "canara", "baroda", "punjab",
    "national", "karnataka", "idbi", "yesb", "yes", "indusind", "federal", "ratnakar", "bandhan", "saraswat",
    "cosmos", "janata", "sahakari", "cooperative", "coop", "credit", "debit", "ref", "reference", "utr", "number",
    "charges", "interest", "opening", "uncleared", "when", "books", "started", "being", "amount", "rupees", "only",
}


def _identifiers(text: Optional[str]) -> List[str]:
    """Cheque numbers, UTRs and bank references written in a piece of text: runs of letters and digits with at least
    four digits ("Cheque No. 493249", "Ref. FT-B65YXE6080", "UTR 615155222331")."""
    out = []
    for token in re.findall(r"[A-Za-z0-9]+(?:[-/][A-Za-z0-9]+)*", text or ""):
        if sum(ch.isdigit() for ch in token) >= 4:
            out.append(token)
    return out


def _name_words(text: Optional[str]) -> set:
    return {w for w in re.findall(r"[a-z]{4,}", (text or "").lower()) if w not in _NOT_A_NAME}


def _names_agree(row: BankStatementEntry, words: set) -> bool:
    """At least two words of the payer's / payee's name in the books are in the bank's description ("Pravin Krishna
    Rawool" in "NEFT/PRAVIN KRISHNA RAWOOLUTIB..."). A long word may run into the next one, as banks print them."""
    desc = (row.description or "").lower()
    squashed = re.sub(r"[^a-z]", "", desc)
    bank_words = set(re.findall(r"[a-z]+", desc))
    hits = {w for w in words if w in bank_words or (len(w) >= 5 and w in squashed)}
    return len(hits) >= 2


def statement_line_key(txn_date, amount, direction, reference, description) -> tuple:
    """What makes two statement lines the same line: the bank's reference identifies it; without one, what it says does."""
    return (txn_date, Decimal(amount), direction, reference or "", "" if reference else (description or "")[:500])


class BankReconciliationService:

    def __init__(self, db: Session, accounts: Optional[AccountsService] = None):
        self.db = db
        self.accounts = accounts or AccountsService(db)
        self._source_refs: Dict[UUID, List[str]] = {}       # payment id -> its UTR / cheque no. (see _clues)

    # ── Helpers ───────────────────────────────────────────────────────────────

    def bank_account(self, society_id: UUID, account_id: Optional[UUID] = None) -> Account:
        """The bank ledger to reconcile: the one asked for, else the society's default bank."""
        if account_id is None:
            return self.accounts.default_bank(society_id)
        account = self.db.query(Account).filter(Account.id == account_id).first()
        if not account or account.society_id != society_id:
            raise HTTPException(404, "Bank ledger not found in this society")
        if not account.is_bank:
            raise HTTPException(422, "Only a bank ledger is reconciled — cash has no bank statement")
        return account

    def bank_accounts(self, society_id: UUID) -> List[Account]:
        return [a for a in self.accounts.list_accounts(society_id) if a.is_bank]

    def home_ledger_id(self, society_id: UUID, ledger_id: Optional[UUID] = None) -> Optional[UUID]:
        """The bank ledger a statement belongs to: the one named, else the society's only bank ledger (nothing else
        could be meant), else none."""
        if ledger_id is not None:
            return ledger_id
        banks = self.bank_accounts(society_id)
        return banks[0].id if len(banks) == 1 else None

    def _belongs_to(self, society_id: UUID, account: Account):
        """Statement rows of this bank ledger. A row saved with no bank (older imports) belongs to the default bank only,
        so it is listed once, not under every bank the society has."""
        mine = BankStatementEntry.bank_account_id == account.id
        if self.accounts.default_bank(society_id).id == account.id:
            return mine | BankStatementEntry.bank_account_id.is_(None)
        return mine

    def rows_for(self, society_id: UUID, account_id: Optional[UUID] = None, match_status: Optional[str] = None,
                 limit: int = 500, skip: int = 0) -> List[BankStatementEntry]:
        """The statement rows of one bank ledger, newest first, each line once: a row saved with no bank is hidden when
        the same line is also stored against a bank (a statement imported twice, with and without the bank chosen)."""
        account = self.bank_account(society_id, account_id)
        q = (self.db.query(BankStatementEntry).options(joinedload(BankStatementEntry.matched_submission))
             .filter(BankStatementEntry.society_id == society_id, BankStatementEntry.is_active == True,  # noqa: E712
                     self._belongs_to(society_id, account)))
        every = q.order_by(BankStatementEntry.txn_date.desc(), BankStatementEntry.created_at.desc()).all()
        seen: Dict[tuple, int] = {}
        for r in every:
            if r.bank_account_id is not None:
                k = statement_line_key(r.txn_date, r.amount, r.direction, r.reference, r.description)
                seen[k] = seen.get(k, 0) + 1
        out = []
        for r in every:
            if r.bank_account_id is None:
                k = statement_line_key(r.txn_date, r.amount, r.direction, r.reference, r.description)
                if seen.get(k, 0) > 0:                       # the same line is stored against the bank: hide this copy
                    seen[k] -= 1
                    continue
            if match_status is None or r.match_status.value == match_status:
                out.append(r)
        return out[skip:skip + limit]

    def _live_lines(self, society_id: UUID, account_id: UUID):
        """The bank ledger's lines that stand in the books: approved, not cancelled, and not a voucher that was
        reversed or the reversal of one (the pair nets to nothing and the bank never sees either)."""
        return (self.db.query(VoucherEntry).join(Voucher, Voucher.id == VoucherEntry.voucher_id)
                .options(joinedload(VoucherEntry.voucher).joinedload(Voucher.vendor))
                .filter(Voucher.society_id == society_id, VoucherEntry.account_id == account_id,
                        Voucher.is_cancelled == False, Voucher.approval_status == "approved",  # noqa: E712
                        Voucher.reversed_at.is_(None), Voucher.reversal_of_id.is_(None)))

    def _audit(self, voucher: Voucher, user: Optional[User], **values) -> None:
        AuditService.log(db=self.db, action=AuditAction.UPDATE, module="accounts", entity_id=str(voucher.id),
                         entity_type="BankReconciliation", user=user, new_values=values)

    def _line_out(self, e: VoucherEntry, as_on: Optional[date] = None) -> dict:
        v = e.voucher
        amount = money(e.debit) or money(e.credit)
        who = v.vendor.company_name if v.vendor else None
        return {
            "entry_id": str(e.id), "voucher_id": str(v.id), "voucher_number": v.voucher_number,
            "voucher_type": v.voucher_type, "date": v.voucher_date.isoformat(),
            "reference": v.reference, "narration": e.narration or v.narration, "party": who,
            "amount": str(amount), "direction": "deposit" if money(e.debit) else "payment",
            "cleared_date": e.cleared_date.isoformat() if e.cleared_date else None,
            "days_pending": max(0, ((as_on or society_today(self.db, v.society_id)) - v.voucher_date).days),
        }

    # ── Opening uncleared items ───────────────────────────────────────────────

    @staticmethod
    def _item_number(i: BankOpeningItem) -> str:
        return f"OPENING/{i.item_date:%d%m%y}/{str(i.id)[:4].upper()}"

    def _item_out(self, i: BankOpeningItem, as_on: Optional[date] = None) -> dict:
        """An opening item in the same shape as a line of the books, so every list and every action takes either."""
        return {
            "entry_id": str(i.id), "voucher_id": str(i.id), "voucher_number": self._item_number(i),
            "voucher_type": "opening", "date": i.item_date.isoformat(), "reference": i.reference,
            "narration": i.description or "Uncleared when the books started", "party": None,
            "amount": str(money(i.amount)), "direction": "deposit" if i.direction == "deposit" else "payment",
            "cleared_date": i.cleared_date.isoformat() if i.cleared_date else None,
            "days_pending": max(0, ((as_on or society_today(self.db, i.society_id)) - i.item_date).days),
            "is_opening": True,
        }

    def _items(self, society_id: UUID, ids: List[UUID]) -> List[BankOpeningItem]:
        if not ids:
            return []
        return (self.db.query(BankOpeningItem).filter(
            BankOpeningItem.id.in_(list(ids)), BankOpeningItem.society_id == society_id,
            BankOpeningItem.is_active == True).all())  # noqa: E712

    def _split(self, society_id: UUID, ids: List[UUID]) -> "tuple[List[UUID], List[BankOpeningItem]]":
        """The ids that are lines of the books, and the opening items among them."""
        ids = list(dict.fromkeys(ids))
        items = self._items(society_id, ids)
        mine = {i.id for i in items}
        return [x for x in ids if x not in mine], items

    def _open_items(self, society_id: UUID, account_id: UUID, as_on: date) -> List[BankOpeningItem]:
        """Opening items of the ledger not cleared by the bank as on the date."""
        return [i for i in self.db.query(BankOpeningItem).filter(
            BankOpeningItem.society_id == society_id, BankOpeningItem.bank_account_id == account_id,
            BankOpeningItem.is_active == True, BankOpeningItem.item_date <= as_on)  # noqa: E712
            .order_by(BankOpeningItem.item_date, BankOpeningItem.created_at).all()
            if i.cleared_date is None or i.cleared_date > as_on]

    def _release_item(self, i: BankOpeningItem) -> None:
        i.cleared_date = i.cleared_by = None
        for row in self.db.query(BankStatementEntry).filter(BankStatementEntry.matched_opening_item_id == i.id):
            row.match_status, row.matched_opening_item_id = BankStatementMatchStatus.UNMATCHED, None
            row.matched_by = row.matched_at = None

    def _audit_items(self, items: List[BankOpeningItem], user: Optional[User], **values) -> None:
        AuditService.log(db=self.db, action=AuditAction.UPDATE, module="accounts", entity_id=str(items[0].id),
                         entity_type="BankOpeningItem", user=user,
                         new_values={"items": [self._item_number(i) for i in items], **values})

    def opening_items(self, society_id: UUID, account_id: Optional[UUID] = None) -> List[dict]:
        account = self.bank_account(society_id, account_id)
        rows = (self.db.query(BankOpeningItem).filter(
            BankOpeningItem.society_id == society_id, BankOpeningItem.bank_account_id == account.id,
            BankOpeningItem.is_active == True)  # noqa: E712
            .order_by(BankOpeningItem.item_date, BankOpeningItem.created_at).all())
        return [{**self._item_out(i), "id": str(i.id), "description": i.description} for i in rows]

    def add_opening_item(self, society_id: UUID, account_id: Optional[UUID], item_date: date, direction: str,
                         amount: Decimal, reference: Optional[str], description: Optional[str], user: User) -> dict:
        """Record a cheque issued / deposit made before the books started that the bank had not cleared by then."""
        account = self.bank_account(society_id, account_id)
        if direction not in ("payment", "deposit"):
            raise HTTPException(422, "An opening item is a payment (a cheque issued) or a deposit")
        if money(amount) <= ZERO:
            raise HTTPException(422, "The amount must be more than zero")
        if item_date > society_today(self.db, society_id):
            raise HTTPException(422, "An opening item can't be dated in the future")
        item = BankOpeningItem(society_id=society_id, bank_account_id=account.id, item_date=item_date,
                               direction=direction, amount=money(amount), reference=(reference or "").strip() or None,
                               description=(description or "").strip() or None, created_by=user.id)
        self.db.add(item)
        self.db.flush()
        AuditService.log(db=self.db, action=AuditAction.CREATE, module="accounts", entity_id=str(item.id),
                         entity_type="BankOpeningItem", user=user,
                         new_values={"account": account.name, "date": item_date.isoformat(), "direction": direction,
                                     "amount": str(item.amount), "reference": item.reference})
        self.db.commit()
        return {**self._item_out(item), "id": str(item.id), "description": item.description}

    def delete_opening_item(self, society_id: UUID, item_id: UUID, user: User) -> None:
        (item,) = self._items(society_id, [item_id]) or [None]
        if item is None:
            raise HTTPException(404, "Opening item not found in this society")
        if item.cleared_date is not None:
            raise HTTPException(409, "The bank has cleared this item: undo the clearing first, then remove it")
        item.is_active = False
        AuditService.log(db=self.db, action=AuditAction.DELETE, module="accounts", entity_id=str(item.id),
                         entity_type="BankOpeningItem", user=user,
                         new_values={"amount": str(item.amount), "reference": item.reference})
        self.db.commit()

    # ── The statement ─────────────────────────────────────────────────────────

    def statement(self, society_id: UUID, account_id: Optional[UUID] = None, as_on: Optional[date] = None,
                  bank_balance: Optional[Decimal] = None) -> dict:
        """The Bank Reconciliation Statement of one bank ledger as on a date (default today), checked against the balance
        the bank's statement shows that day: the one given, else the one stored from the imported PDF / typed in."""
        as_on = as_on or society_today(self.db, society_id)
        account = self.bank_account(society_id, account_id)
        book = signed_opening(account) + self.accounts._movements(
            society_id, upto=as_on, account_id=account.id).get(account.id, ZERO)

        lines = (self._live_lines(society_id, account.id)
                 .filter(Voucher.voucher_date <= as_on)
                 .order_by(Voucher.voucher_date, Voucher.created_at, VoucherEntry.line_no).all())
        pending = [e for e in lines if e.cleared_date is None or e.cleared_date > as_on]
        deposits = [e for e in pending if money(e.debit)]
        payments = [e for e in pending if money(e.credit)]
        items = self._open_items(society_id, account.id, as_on)          # uncleared when the books started
        item_deposits = [i for i in items if i.direction == "deposit"]
        item_payments = [i for i in items if i.direction == "payment"]
        deposits_total = (sum((money(e.debit) for e in deposits), ZERO)
                          + sum((money(i.amount) for i in item_deposits), ZERO))
        payments_total = (sum((money(e.credit) for e in payments), ZERO)
                          + sum((money(i.amount) for i in item_payments), ZERO))
        per_bank = book + payments_total - deposits_total

        unmatched = (self.db.query(BankStatementEntry).filter(
            BankStatementEntry.society_id == society_id, BankStatementEntry.is_active == True,  # noqa: E712
            BankStatementEntry.match_status == BankStatementMatchStatus.UNMATCHED,
            self._belongs_to(society_id, account)).count())
        out = {
            "account_id": str(account.id), "account_name": account.name, "bank_name": account.bank_name,
            "as_on": as_on.isoformat(),
            "balance_per_books": str(money(book)),
            "payments_not_cleared": [self._item_out(i, as_on) for i in item_payments]
                                    + [self._line_out(e, as_on) for e in payments],
            "payments_not_cleared_total": str(payments_total),
            "deposits_not_cleared": [self._item_out(i, as_on) for i in item_deposits]
                                    + [self._line_out(e, as_on) for e in deposits],
            "deposits_not_cleared_total": str(deposits_total),
            "balance_per_bank": str(money(per_bank)),
            "uncleared_count": len(pending) + len(items), "unmatched_statement_rows": unmatched,
        }
        out.update(self._proof(society_id, account, as_on, money(per_bank), bank_balance))
        return out

    def _bank_only_rows(self, society_id: UUID, account: Account, as_on: date) -> List[BankStatementEntry]:
        """Statement rows up to the date that are in no line of the books *as on that date*: the bank's own charges,
        interest and direct credits, a transaction the society has not entered yet, and a row matched to a line of the
        books dated after the date (the bank had the money on the day; the books recorded it later, so on the day it is
        still the bank's own item -- the same rule that leaves a book line uncleared until the bank's day)."""
        rows = (self.db.query(BankStatementEntry).filter(
            BankStatementEntry.society_id == society_id, BankStatementEntry.is_active == True,  # noqa: E712
            BankStatementEntry.txn_date <= as_on, self._belongs_to(society_id, account))
            .order_by(BankStatementEntry.txn_date, BankStatementEntry.created_at).all())
        matched = [r.matched_entry_id for r in rows
                   if r.match_status == BankStatementMatchStatus.MATCHED and r.matched_entry_id]
        dated: Dict[UUID, date] = dict(
            self.db.query(VoucherEntry.id, Voucher.voucher_date).join(Voucher, Voucher.id == VoucherEntry.voucher_id)
            .filter(VoucherEntry.id.in_(matched)).all()) if matched else {}
        return [r for r in rows if r.match_status != BankStatementMatchStatus.MATCHED
                or (r.matched_entry_id in dated and dated[r.matched_entry_id] > as_on)]

    @staticmethod
    def _bank_only_out(r: BankStatementEntry) -> dict:
        return {"id": str(r.id), "txn_date": r.txn_date.isoformat(), "description": r.description,
                "reference": r.reference, "amount": str(r.amount), "direction": r.direction,
                "match_status": r.match_status.value, "ignore_reason": r.ignore_reason}

    def _proof(self, society_id: UUID, account: Account, as_on: date, per_bank: Decimal,
               typed: Optional[Decimal]) -> dict:
        """Balance per the bank's statement, the difference from the computed balance, and what explains it."""
        stored = (self.db.query(BankStatementBalance).filter(
            BankStatementBalance.bank_account_id == account.id, BankStatementBalance.as_on == as_on).first())
        latest = (self.db.query(BankStatementBalance).filter(BankStatementBalance.bank_account_id == account.id)
                  .order_by(BankStatementBalance.as_on.desc()).first())
        bank_only = self._bank_only_rows(society_id, account, as_on)
        listed = [r for r in bank_only if r.match_status == BankStatementMatchStatus.UNMATCHED]
        ignored = [r for r in bank_only if r.match_status == BankStatementMatchStatus.IGNORED]
        credits = sum((r.amount for r in bank_only if r.direction == "credit"), ZERO)
        debits = sum((r.amount for r in bank_only if r.direction != "credit"), ZERO)
        todo = list(listed)
        proof = {
            "statement_balance": None, "statement_balance_source": None, "difference": None, "unexplained": None,
            "status": "no_statement_balance",
            "latest_statement": {"as_on": latest.as_on.isoformat(), "balance": str(money(latest.balance))}
            if latest else None,
            "bank_only_rows": [],
            "bank_only_credits": str(credits), "bank_only_debits": str(debits),
        }
        balance, source = (money(typed), "typed") if typed is not None else (
            (money(stored.balance), stored.source) if stored else (None, None))
        if balance is None:
            proof["bank_only_rows"] = [self._bank_only_out(r) for r in listed]
            return proof
        difference = per_bank - balance
        # An ignored row is still the bank's money. While the balances differ it is listed by name, so it can be
        # brought back and recorded; once they agree without it (a wrong or repeated line) it is left out.
        if difference != ZERO:
            listed = [r for r in bank_only if r in listed or r in ignored]
        else:
            credits -= sum((r.amount for r in ignored if r.direction == "credit"), ZERO)
            debits -= sum((r.amount for r in ignored if r.direction != "credit"), ZERO)
            proof.update(bank_only_credits=str(credits), bank_only_debits=str(debits))
        proof["bank_only_rows"] = [self._bank_only_out(r) for r in listed]
        # the bank holds credits the books lack (the books are short by them) and has paid debits the books lack
        unexplained = difference + credits - debits
        # Reconciled only when the balances agree AND nothing the bank did is still waiting to be recorded in the books:
        # a charge and a credit that happen to cancel out leave the totals equal while the books are still incomplete.
        proof.update(statement_balance=str(balance), statement_balance_source=source,
                     difference=str(money(difference)), unexplained=str(money(unexplained)),
                     status="reconciled" if difference == ZERO and not todo else (
                         "bank_items_to_book" if unexplained == ZERO else "difference"))
        return proof

    def set_statement_balance(self, society_id: UUID, account_id: Optional[UUID], as_on: date, balance: Decimal,
                              user: Optional[User], source: str = "manual", commit: bool = True) -> BankStatementBalance:
        """Keep the balance the bank statement shows on a day (replacing an earlier one for the same day)."""
        account = self.bank_account(society_id, account_id)
        if as_on > society_today(self.db, society_id):
            raise HTTPException(422, "The bank statement can't show a balance in the future")
        row = (self.db.query(BankStatementBalance).filter(
            BankStatementBalance.bank_account_id == account.id, BankStatementBalance.as_on == as_on).first())
        if row is None:
            row = BankStatementBalance(society_id=society_id, bank_account_id=account.id, as_on=as_on)
            self.db.add(row)
        row.balance, row.source, row.entered_by = money(balance), source, user.id if user else None
        if commit:
            self.db.commit()
        else:
            self.db.flush()
        return row

    def cleared_lines(self, society_id: UUID, account_id: Optional[UUID] = None, date_from: Optional[date] = None,
                      date_to: Optional[date] = None) -> List[dict]:
        """Lines already cleared, most recent first — to review or to take back a mistake."""
        account = self.bank_account(society_id, account_id)
        q = self._live_lines(society_id, account.id).filter(VoucherEntry.cleared_date.isnot(None))
        if date_from:
            q = q.filter(VoucherEntry.cleared_date >= date_from)
        if date_to:
            q = q.filter(VoucherEntry.cleared_date <= date_to)
        out = [self._line_out(e) for e in q.order_by(VoucherEntry.cleared_date.desc(), Voucher.voucher_date.desc())
               .limit(500).all()]
        iq = self.db.query(BankOpeningItem).filter(
            BankOpeningItem.society_id == society_id, BankOpeningItem.bank_account_id == account.id,
            BankOpeningItem.is_active == True, BankOpeningItem.cleared_date.isnot(None))  # noqa: E712
        if date_from:
            iq = iq.filter(BankOpeningItem.cleared_date >= date_from)
        if date_to:
            iq = iq.filter(BankOpeningItem.cleared_date <= date_to)
        out += [self._item_out(i) for i in iq.all()]
        out.sort(key=lambda x: (x["cleared_date"], x["date"]), reverse=True)
        return out[:500]

    # ── Clearing ──────────────────────────────────────────────────────────────

    def _lines_to_clear(self, society_id: UUID, entry_ids: List[UUID]) -> List[VoucherEntry]:
        ids = list(dict.fromkeys(entry_ids))
        rows = (self.db.query(VoucherEntry).join(Voucher, Voucher.id == VoucherEntry.voucher_id)
                .options(joinedload(VoucherEntry.voucher), joinedload(VoucherEntry.account))
                .filter(VoucherEntry.id.in_(ids), Voucher.society_id == society_id).all())
        if len(rows) != len(ids):
            raise HTTPException(404, "A line to reconcile was not found in this society")
        for e in rows:
            v = e.voucher
            if not e.account or not e.account.is_bank:
                raise HTTPException(422, f"{v.voucher_number}: only a line on a bank ledger can be reconciled")
            if v.is_cancelled or v.approval_status != "approved" or v.reversed_at is not None or v.reversal_of_id:
                raise HTTPException(422, f"{v.voucher_number} is not a live entry in the books — it can't be reconciled")
        return rows

    def _after_cleared(self, e: VoucherEntry, on: date, user: Optional[User]) -> None:
        """A resident's online payment is confirmed once its money shows in the bank."""
        v = e.voucher
        if v.source_type == "online_payment" and v.source_id:
            sub = self.db.get(OnlinePaymentSubmission, v.source_id)
            if sub and sub.status == ReconciliationStatus.PENDING:
                sub.status = ReconciliationStatus.RECONCILED
                sub.reviewed_by = user.id if user else None
                sub.reviewed_at = datetime.utcnow()

    def clear(self, society_id: UUID, entry_ids: List[UUID], cleared_date: date, user: User) -> int:
        """Mark lines of a bank ledger as cleared by the bank on `cleared_date`."""
        if cleared_date > society_today(self.db, society_id):
            raise HTTPException(422, "The bank can't have cleared it in the future")
        entry_ids, items = self._split(society_id, entry_ids)
        for i in items:
            if cleared_date < i.item_date:
                raise HTTPException(422, f"{self._item_number(i)} is dated {i.item_date:%d %b %Y} -- "
                                         "the bank can't have cleared it earlier")
        rows = self._lines_to_clear(society_id, entry_ids) if entry_ids else []
        for i in items:
            i.cleared_date, i.cleared_by = cleared_date, user.id if user else None
        if items:
            self._audit_items(items, user, cleared_date=cleared_date.isoformat())
        if not rows:
            self.db.commit()
            return len(items)
        for e in rows:
            if cleared_date < e.voucher.voucher_date:
                raise HTTPException(422, f"{e.voucher.voucher_number} is dated {e.voucher.voucher_date:%d %b %Y} — "
                                         f"the bank can't have cleared it earlier")
        for e in rows:
            e.cleared_date, e.cleared_by = cleared_date, user.id if user else None
            self._after_cleared(e, cleared_date, user)
        self._audit(rows[0].voucher, user, cleared=[e.voucher.voucher_number for e in rows],
                    cleared_date=cleared_date)
        self.db.commit()
        return len(rows) + len(items)

    def unclear(self, society_id: UUID, entry_ids: List[UUID], user: User) -> int:
        """Take back a clearing made by mistake. A line matched to a statement row is released from it too -- and when
        several lines were cleared together by one row, the whole group goes back."""
        entry_ids, items = self._split(society_id, entry_ids)
        for i in items:
            self._release_item(i)
        if items:
            self._audit_items(items, user, uncleared=True)
        if not entry_ids:
            self.db.commit()
            return len(items)
        rows = self._lines_to_clear(society_id, entry_ids)
        group_rows = {e.matched_row_id for e in rows if e.matched_row_id}
        if group_rows:
            have = {e.id for e in rows}
            rows += [e for e in self.db.query(VoucherEntry).filter(VoucherEntry.matched_row_id.in_(group_rows))
                     .options(joinedload(VoucherEntry.voucher)).all() if e.id not in have]
        for e in rows:
            e.cleared_date = e.cleared_by = e.matched_row_id = None
            for row in self.db.query(BankStatementEntry).filter(BankStatementEntry.matched_entry_id == e.id):
                row.match_status, row.matched_entry_id = BankStatementMatchStatus.UNMATCHED, None
                row.matched_by = row.matched_at = None
        for row_id in group_rows:
            row = self.db.get(BankStatementEntry, row_id)
            if row is not None:
                row.match_status, row.matched_entry_id = BankStatementMatchStatus.UNMATCHED, None
                row.matched_by = row.matched_at = None
        self._audit(rows[0].voucher, user, uncleared=[e.voucher.voucher_number for e in rows])
        self.db.commit()
        return len(rows) + len(items)

    def clear_for_source(self, source_type: str, source_id: UUID, on: date, user: Optional[User]) -> Optional[UUID]:
        """Clear the bank line of the voucher posted for a bill or payment (used when the billing screen confirms an
        online payment against the bank statement). Returns the bank ledger it was on, or None when there is none."""
        v = self.db.query(Voucher).filter(
            Voucher.source_type == source_type, Voucher.source_id == source_id, Voucher.is_cancelled == False,  # noqa: E712
            Voucher.approval_status == "approved", Voucher.reversed_at.is_(None)).first()
        if not v:
            return None
        for e in v.entries:
            if e.account and e.account.is_bank:
                if e.cleared_date is None:
                    e.cleared_date, e.cleared_by = max(on, v.voucher_date), user.id if user else None
                return e.account_id
        return None

    # ── Matching statement rows to the books ─────────────────────────────────

    def _line(self, society_id: UUID, line_id: UUID) -> BankStatementEntry:
        row = self.db.query(BankStatementEntry).filter(BankStatementEntry.id == line_id).first()
        if not row or row.society_id != society_id:
            raise HTTPException(404, "Bank statement row not found")
        return row

    def _candidates(self, society_id: UUID, row: BankStatementEntry) -> list:
        """The books' lines (and opening items) a statement row could be: same amount, the opposite side of the bank
        ledger (money the bank received is a debit in the books), not cleared yet, dated near the row."""
        accounts = [row.bank_account_id] if row.bank_account_id else [a.id for a in self.bank_accounts(society_id)]
        if not accounts:
            return []
        credit = row.direction == "credit"
        before, after = (CREDIT_WINDOW_BEFORE, CREDIT_WINDOW_AFTER) if credit else (DEBIT_WINDOW_BEFORE, DEBIT_WINDOW_AFTER)
        found: list = []
        for account_id in accounts:
            q = (self._live_lines(society_id, account_id).filter(
                VoucherEntry.cleared_date.is_(None),
                Voucher.voucher_date >= row.txn_date - timedelta(days=before),
                Voucher.voucher_date <= row.txn_date + timedelta(days=after)))
            q = q.filter(VoucherEntry.debit == row.amount) if credit else q.filter(VoucherEntry.credit == row.amount)
            found += q.all()
        found += (self.db.query(BankOpeningItem).filter(
            BankOpeningItem.society_id == society_id, BankOpeningItem.bank_account_id.in_(accounts),
            BankOpeningItem.is_active == True, BankOpeningItem.cleared_date.is_(None),  # noqa: E712
            BankOpeningItem.direction == ("deposit" if credit else "payment"),
            BankOpeningItem.amount == row.amount,
            BankOpeningItem.item_date >= row.txn_date - timedelta(days=before),
            BankOpeningItem.item_date <= row.txn_date + timedelta(days=after)).all())
        return found

    @staticmethod
    def _day_of(c) -> date:
        return c.item_date if isinstance(c, BankOpeningItem) else c.voucher.voucher_date

    def _clues(self, c) -> "tuple[List[str], set]":
        """What the books know about a line that the bank may print too: its references (the voucher's, the cheque
        number and UTR of the payment it records, and any written in the narration) and the words of the name."""
        if isinstance(c, BankOpeningItem):
            return [x for x in [c.reference] if x] + _identifiers(c.description), _name_words(c.description)
        v = c.voucher
        refs = [x for x in [v.reference] if x]
        if v.source_type in ("payment_receipt", "online_payment", "shifting_payment") and v.source_id:
            cache = self._source_refs
            if v.source_id not in cache:
                from app.modules.billing.models.billing import PaymentReceipt
                from app.modules.shifting.models.shifting import ShiftingPayment
                model = {"payment_receipt": PaymentReceipt, "online_payment": OnlinePaymentSubmission,
                         "shifting_payment": ShiftingPayment}[v.source_type]
                src = self.db.get(model, v.source_id)
                cache[v.source_id] = [x for x in [getattr(src, "transaction_ref", None),
                                                  getattr(src, "cheque_number", None)] if x] if src else []
            refs += cache[v.source_id]
        text = " ".join(x for x in [c.narration, v.narration, v.vendor.company_name if v.vendor else None] if x)
        return refs + _identifiers(text), _name_words(text)

    def _score(self, row: BankStatementEntry, c) -> int:
        """2: a reference agrees (cheque no. / UTR); 1: the name agrees; 0: only the amount and the date agree."""
        refs, words = self._clues(c)
        if any(_ref_agrees(row, r) for r in refs):
            return 2
        return 1 if _names_agree(row, words) else 0

    def suggestions(self, society_id: UUID, line_id: UUID) -> List[dict]:
        """The books' own lines this statement row could be (see _candidates). The ones whose reference agrees come
        first, then the ones whose name agrees, then the nearest in date."""
        row = self._line(society_id, line_id)
        scored = [(self._score(row, c), abs((self._day_of(c) - row.txn_date).days), c)
                  for c in self._candidates(society_id, row)]
        scored.sort(key=lambda t: (-t[0], t[1]))
        return [{**(self._item_out(c) if isinstance(c, BankOpeningItem) else self._line_out(c)),
                 "reference_matches": sc == 2, "name_matches": sc == 1} for sc, _d, c in scored]

    def confirm_match(self, society_id: UUID, line_id: UUID, entry_id: UUID, user: User) -> BankStatementEntry:
        row = self._line(society_id, line_id)
        if row.match_status != BankStatementMatchStatus.UNMATCHED:
            raise HTTPException(409, f"This statement row is already {row.match_status.value}")
        items = self._items(society_id, [entry_id])
        if items:
            return self._match_item(row, items[0], [row], user)
        (e,) = self._lines_to_clear(society_id, [entry_id])
        if e.cleared_date is not None:
            raise HTTPException(409, f"{e.voucher.voucher_number} is already reconciled")
        if row.bank_account_id and row.bank_account_id != e.account_id:
            raise HTTPException(422, "That line is on a different bank account than this statement")
        credit = row.direction == "credit"
        if money(e.debit if credit else e.credit) != money(row.amount):
            raise HTTPException(422, "The amount or the side (deposit / payment) doesn't agree with the statement row")
        e.cleared_date, e.cleared_by = max(row.txn_date, e.voucher.voucher_date), user.id
        row.match_status, row.matched_entry_id = BankStatementMatchStatus.MATCHED, e.id
        row.matched_by, row.matched_at, row.bank_account_id = user.id, datetime.utcnow(), e.account_id
        self._after_cleared(e, e.cleared_date, user)
        self._audit(e.voucher, user, matched_statement_row=str(row.id), amount=row.amount,
                    cleared_date=e.cleared_date)
        self.db.commit()
        self.db.refresh(row)
        return row

    def _match_item(self, row: BankStatementEntry, item: BankOpeningItem, rows: List[BankStatementEntry],
                    user: User) -> BankStatementEntry:
        """Clear an opening item by one or more statement rows of the same side and the same total."""
        if item.cleared_date is not None:
            raise HTTPException(409, f"{self._item_number(item)} is already reconciled")
        credit = item.direction == "deposit"
        if any((r.direction == "credit") != credit for r in rows):
            raise HTTPException(422, "A bank credit is matched to an opening deposit, and a bank debit to an opening "
                                     "payment (a cheque)")
        if any(r.bank_account_id and r.bank_account_id != item.bank_account_id for r in rows):
            raise HTTPException(422, "That item is on a different bank account than this statement")
        total = sum((money(r.amount) for r in rows), ZERO)
        if total != money(item.amount):
            raise HTTPException(422, f"The bank rows total {total} but the opening item is {money(item.amount)}")
        item.cleared_date, item.cleared_by = max(max(r.txn_date for r in rows), item.item_date), user.id
        for r in rows:
            r.match_status, r.matched_opening_item_id, r.matched_entry_id = BankStatementMatchStatus.MATCHED, item.id, None
            r.matched_by, r.matched_at, r.bank_account_id = user.id, datetime.utcnow(), item.bank_account_id
        self._audit_items([item], user, matched_statement_rows=[str(r.id) for r in rows],
                          cleared_date=item.cleared_date.isoformat())
        self.db.commit()
        self.db.refresh(row)
        return row

    def auto_match(self, society_id: UUID, account_id: Optional[UUID], user: User) -> dict:
        """Match every statement row that can only mean one line of the books. A row and a line are paired when each
        is the other's single best candidate, best meaning, in order:

          * the bank's reference agrees with one the books hold (the voucher's, the cheque number or UTR of the
            payment it records, or one written in its narration);
          * the payer's / payee's name in the books is in the bank's description;
          * only the amount and side agree -- then the line must be within 3 days of the row and be the only line
            that row could be, and the row the only one that line could be.

        Anything doubtful is left for a person. Pairs found free other rows, so it looks again until nothing changes.
        The answer says how many were left, and why: no line of that amount near the date, or more than one."""
        rows = (self.db.query(BankStatementEntry).filter(
            BankStatementEntry.society_id == society_id, BankStatementEntry.is_active == True,  # noqa: E712
            BankStatementEntry.match_status == BankStatementMatchStatus.UNMATCHED)
            .order_by(BankStatementEntry.txn_date).all())
        if account_id is not None:
            account = self.bank_account(society_id, account_id)
            home_is_default = self.accounts.default_bank(society_id).id == account.id
            rows = [r for r in rows if r.bank_account_id == account.id or (r.bank_account_id is None and home_is_default)]
        matched = 0
        for _pass in range(5):
            open_rows = [r for r in rows if r.match_status == BankStatementMatchStatus.UNMATCHED]
            options: Dict[UUID, list] = {}               # row -> [(score, days, candidate)]
            claims: Dict[UUID, list] = {}                # candidate -> [(score, days, row)]
            for r in open_rows:
                opts = [(self._score(r, c), abs((self._day_of(c) - r.txn_date).days), c)
                        for c in self._candidates(society_id, r)]
                options[r.id] = opts
                for sc, days, c in opts:
                    claims.setdefault(c.id, []).append((sc, days, r))
            pairs = []
            for r in open_rows:
                opts = options[r.id]
                if not opts:
                    continue
                top = max(sc for sc, _d, _c in opts)
                best = [(sc, d, c) for sc, d, c in opts if sc == top]
                if len(best) != 1:
                    continue                                # two lines are equally likely
                sc, days, c = best[0]
                rivals = [x for x in claims[c.id] if x[2].id != r.id and x[0] >= sc]
                if rivals:
                    continue                                # another row is as likely for that line
                if sc == 0 and (len(opts) != 1 or len(claims[c.id]) != 1 or days > AUTO_WINDOW_DAYS):
                    continue                                # amount and date alone: only when nothing else could be meant
                pairs.append((r, c))
            if not pairs:
                break
            for r, c in pairs:
                self.confirm_match(society_id, r.id, c.id, user)
                matched += 1
        left = [r for r in rows if r.match_status == BankStatementMatchStatus.UNMATCHED]
        none = sum(1 for r in left if not self._candidates(society_id, r))
        return {"matched": matched, "left_for_a_person": len(left),
                "left_no_entry": none, "left_more_than_one": len(left) - none}

    def match_selected(self, society_id: UUID, row_ids: List[UUID], entry_ids: List[UUID], user: User) -> dict:
        """Match what the treasurer ticked on both sides: lines of the books and rows of the bank statement. The two
        sides must be the same money: credits against deposits, debits against payments, and the same total.
        One row can clear several lines (a deposit slip of cheques) and several rows can clear one line (a payment the
        bank took in parts), but not several against several -- that cannot be told apart later."""
        row_ids, entry_ids = list(dict.fromkeys(row_ids)), list(dict.fromkeys(entry_ids))
        if not row_ids or not entry_ids:
            raise HTTPException(422, "Tick at least one line of the books and one row of the bank statement")
        if len(row_ids) > 1 and len(entry_ids) > 1:
            raise HTTPException(422, "Match one bank row to several lines of the books, or several bank rows to one "
                                     "line -- not several on both sides at once")
        rows = [self._line(society_id, rid) for rid in row_ids]
        for r in rows:
            if r.match_status != BankStatementMatchStatus.UNMATCHED:
                raise HTTPException(409, f"The bank row of {r.txn_date:%d %b %Y} ({r.amount}) is already {r.match_status.value}")
        line_ids, items = self._split(society_id, entry_ids)
        if items:
            if len(entry_ids) != 1:
                raise HTTPException(422, "An opening item is matched on its own: one item to one or more bank rows")
            self._match_item(rows[0], items[0], rows, user)
            return {"rows": len(rows), "lines": 1, "amount": str(money(items[0].amount))}
        entries = self._lines_to_clear(society_id, entry_ids)
        for e in entries:
            if e.cleared_date is not None:
                raise HTTPException(409, f"{e.voucher.voucher_number} is already reconciled")
        credit = rows[0].direction == "credit"
        if any((r.direction == "credit") != credit for r in rows):
            raise HTTPException(422, "Tick bank credits or bank debits, not both together")
        if any(bool(money(e.debit)) != credit for e in entries):
            raise HTTPException(422, "A bank credit is matched to deposits in the books, and a bank debit to payments")
        accounts = {e.account_id for e in entries}
        if len(accounts) != 1 or any(r.bank_account_id and r.bank_account_id not in accounts for r in rows):
            raise HTTPException(422, "The lines and the bank rows must belong to the same bank account")
        rows_total = sum((money(r.amount) for r in rows), ZERO)
        books_total = sum((money(e.debit if credit else e.credit) for e in entries), ZERO)
        if rows_total != books_total:
            raise HTTPException(422, f"The bank rows total {rows_total} but the lines of the books total {books_total} "
                                     f"-- they differ by {abs(rows_total - books_total)}")
        account_id = next(iter(accounts))
        bank_day = max(r.txn_date for r in rows)
        grouped = len(entries) > 1
        for e in entries:
            e.cleared_date, e.cleared_by = max(bank_day, e.voucher.voucher_date), user.id
            e.matched_row_id = rows[0].id if grouped else None
            self._after_cleared(e, e.cleared_date, user)
        for r in rows:
            r.match_status, r.matched_entry_id = BankStatementMatchStatus.MATCHED, entries[0].id
            r.matched_by, r.matched_at, r.bank_account_id = user.id, datetime.utcnow(), account_id
        self._audit(entries[0].voucher, user, matched_statement_rows=[str(r.id) for r in rows],
                    cleared=[e.voucher.voucher_number for e in entries], amount=str(rows_total))
        self.db.commit()
        return {"rows": len(rows), "lines": len(entries), "amount": str(rows_total)}

    def book_row(self, society_id: UUID, line_id: UUID, ledger_id: UUID, user: User,
                 narration: Optional[str] = None) -> BankStatementEntry:
        """Record a bank-only statement row in the books -- bank charges, interest, a direct credit -- the way a
        treasurer does it from the bank statement: a Receipt (money in) or Payment (money out) against the other ledger
        the row belongs to, dated the day the bank did it, and cleared at once because the bank has already done it."""
        row = self._line(society_id, line_id)
        if row.match_status == BankStatementMatchStatus.MATCHED:
            raise HTTPException(409, "This statement row is already matched to the books")
        bank = self.bank_account(society_id, row.bank_account_id)
        other = self.db.query(Account).filter(Account.id == ledger_id).first()
        if not other or other.society_id != society_id or not other.is_active:
            raise HTTPException(422, "Choose a ledger of this society")
        if other.is_cash_or_bank:
            raise HTTPException(422, "Choose the ledger the money belongs to (bank charges, interest ...), not a cash or "
                                     "bank ledger")
        chart = self.accounts.ensure_chart(society_id)
        if other.id in (chart["members_dues"].id, chart["sundry_creditors"].id):
            raise HTTPException(422, f"{other.name} is not booked from here: a resident's payment or a vendor's bill is "
                                     "entered through its own screen, then matched to this row")
        credit = row.direction == "credit"
        amount = money(row.amount)
        vtype = "receipt" if credit else "payment"
        lines = self.accounts._manual_lines(society_id, vtype, [
            {"account_id": bank.id, ("debit" if credit else "credit"): amount},
            {"account_id": other.id, ("credit" if credit else "debit"): amount}])
        note = (narration or "").strip() or f"Per bank statement: {row.description}"
        voucher = self.accounts.build_voucher(
            society_id, vtype, row.txn_date, lines, narration=note[:500], reference=(row.reference or None),
            user=user, approval_status="approved",
            approval_note="Recorded from the bank statement: the bank has already done it")
        voucher.approved_at, voucher.approved_by = datetime.utcnow(), user.id
        entry = next(e for e in voucher.entries if e.account_id == bank.id)
        entry.cleared_date, entry.cleared_by = row.txn_date, user.id
        row.match_status, row.matched_entry_id = BankStatementMatchStatus.MATCHED, entry.id
        row.matched_by, row.matched_at, row.bank_account_id = user.id, datetime.utcnow(), bank.id
        row.ignore_reason = None
        self._audit(voucher, user, booked_statement_row=str(row.id), amount=str(amount), ledger=other.name,
                    voucher_number=voucher.voucher_number)
        self.db.commit()
        self.db.refresh(row)
        return row

    def unmatch(self, society_id: UUID, line_id: UUID, user: User) -> BankStatementEntry:
        row = self._line(society_id, line_id)
        if row.match_status != BankStatementMatchStatus.MATCHED or not (row.matched_entry_id or row.matched_opening_item_id):
            raise HTTPException(409, "Only a row matched to a line of the books can be taken back here")
        self.unclear(society_id, [row.matched_entry_id or row.matched_opening_item_id], user)
        self.db.refresh(row)
        return row

    def unignore(self, society_id: UUID, line_id: UUID, user: User) -> BankStatementEntry:
        """Take back "not in the books -- ignore": the row is unmatched again, to be matched or booked."""
        row = self._line(society_id, line_id)
        if row.match_status != BankStatementMatchStatus.IGNORED:
            raise HTTPException(409, "Only an ignored statement row can be brought back here")
        row.match_status, row.ignore_reason = BankStatementMatchStatus.UNMATCHED, None
        row.matched_by = row.matched_at = None
        AuditService.log(db=self.db, action=AuditAction.UPDATE, module="accounts", entity_id=str(row.id),
                         entity_type="BankReconciliation", user=user, new_values={"unignored_statement_row": str(row.id)})
        self.db.commit()
        self.db.refresh(row)
        return row

    def reset(self, society_id: UUID, account_id: Optional[UUID], user: User, date_from: Optional[date] = None,
              date_to: Optional[date] = None, include_ignored: bool = True, dry_run: bool = False) -> dict:
        """Start the reconciliation of one bank ledger over: every line cleared (optionally only those cleared between
        two dates) goes back to "not cleared", and the statement rows matched to them (or ignored, in the same dates) go
        back to "unmatched". Nothing is deleted: vouchers, imported statement rows and the balances typed from a statement
        stay as they are, so the reconciliation can be done again -- any number of times -- by auto-match or by hand.
        A resident's online payment that the first pass confirmed stays confirmed (as with Undo of a single line).
        With dry_run, only the counts are returned."""
        if date_from and date_to and date_from > date_to:
            raise HTTPException(422, "The start date is after the end date")
        account = self.bank_account(society_id, account_id)
        q = self._live_lines(society_id, account.id).filter(VoucherEntry.cleared_date.isnot(None))
        if date_from:
            q = q.filter(VoucherEntry.cleared_date >= date_from)
        if date_to:
            q = q.filter(VoucherEntry.cleared_date <= date_to)
        lines = q.all()
        ids = {e.id for e in lines}
        groups = {e.matched_row_id for e in lines if e.matched_row_id}
        mine = self.db.query(BankStatementEntry).filter(
            BankStatementEntry.society_id == society_id, BankStatementEntry.is_active == True,  # noqa: E712
            self._belongs_to(society_id, account))
        released = [r for r in mine.filter(BankStatementEntry.match_status == BankStatementMatchStatus.MATCHED).all()
                    if r.matched_entry_id in ids or r.id in groups]
        # a row that was matched to several lines, or a line cleared with its row group, must go back whole
        extra = {e.id for r in released for e in self.db.query(VoucherEntry).filter(
            VoucherEntry.matched_row_id == r.id).all()} - ids
        if extra:
            for e in self.db.query(VoucherEntry).filter(VoucherEntry.id.in_(extra)).all():
                lines.append(e)
            ids |= extra
        ignored = []
        if include_ignored:
            iq = mine.filter(BankStatementEntry.match_status == BankStatementMatchStatus.IGNORED)
            if date_from:
                iq = iq.filter(BankStatementEntry.txn_date >= date_from)
            if date_to:
                iq = iq.filter(BankStatementEntry.txn_date <= date_to)
            ignored = iq.all()
        iq = self.db.query(BankOpeningItem).filter(
            BankOpeningItem.society_id == society_id, BankOpeningItem.bank_account_id == account.id,
            BankOpeningItem.is_active == True, BankOpeningItem.cleared_date.isnot(None))  # noqa: E712
        if date_from:
            iq = iq.filter(BankOpeningItem.cleared_date >= date_from)
        if date_to:
            iq = iq.filter(BankOpeningItem.cleared_date <= date_to)
        items = iq.all()
        released += [r for r in mine.filter(BankStatementEntry.matched_opening_item_id.in_([i.id for i in items])).all()
                     if r not in released] if items else []
        online = sum(1 for e in lines if e.voucher.source_type == "online_payment")
        out = {"dry_run": dry_run, "lines_cleared": len(lines) + len(items), "rows_released": len(released),
               "rows_unignored": len(ignored), "online_payments_kept_confirmed": online}
        if dry_run or not (lines or released or ignored or items):
            return out
        for i in items:
            i.cleared_date = i.cleared_by = None
        for e in lines:
            e.cleared_date = e.cleared_by = e.matched_row_id = None
        for r in released + ignored:
            r.match_status, r.matched_entry_id, r.matched_opening_item_id = BankStatementMatchStatus.UNMATCHED, None, None
            r.matched_by = r.matched_at = r.ignore_reason = None
        AuditService.log(db=self.db, action=AuditAction.UPDATE, module="accounts", entity_id=str(account.id),
                         entity_type="BankReconciliation", user=user,
                         new_values={"reset": True, "account": account.name, "date_from": str(date_from or ""),
                                     "date_to": str(date_to or ""), **{k: v for k, v in out.items() if k != "dry_run"}})
        self.db.commit()
        return out
