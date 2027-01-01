"""The shifting settings of a society, and the group and two income ledgers its charges are credited to. Nothing is
created for a society until it saves these settings."""
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.audit_log import AuditAction
from app.models.user import User
from app.modules.accounts.models.accounts import Account, AccountGroup
from app.modules.accounts.services.accounts_service import AccountsService
from app.modules.shifting.models.shifting import INWARD, OUTWARD, ShiftingSettings
from app.modules.shifting.repositories.shifting_repo import ShiftingSettingsRepo
from app.services.audit_service import AuditService

GROUP_KEY = "shifting_charges"
GROUP_NAME = "Shifting Charges Received"
# type -> (system key of its ledger, ledger name)
LEDGERS = {INWARD: ("shifting_inward", "Inward Shifting Charges"),
           OUTWARD: ("shifting_outward", "Outward Shifting Charges")}
LEDGER_KEYS = frozenset(key for key, _ in LEDGERS.values())


class ShiftingSetupService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = ShiftingSettingsRepo(db)
        self.accounts = AccountsService(db)

    def get(self, society_id: UUID):
        return self.repo.for_society(society_id)

    def save(self, society_id: UUID, data: dict, user: User, request=None) -> ShiftingSettings:
        if data["gst_enabled"]:
            raise HTTPException(422, "GST on shifting charges can't be switched on yet: its tax set-up and GST "
                                     "reporting have not been verified")
        self.accounts.ensure_chart(society_id)          # before adding ledgers of our own: see ensure_chart
        # Every reason to refuse is checked before anything is written, so a refusal leaves nothing half-made.
        group = self._find_group(society_id)
        found = {kind: self._find_ledger(society_id, group, key, name, data["move_existing_ledgers"])
                 for kind, (key, name) in LEDGERS.items()}
        group = self._group(society_id, group)
        ledgers = {kind: self._ledger(society_id, group, found[kind], key, name, user)
                   for kind, (key, name) in LEDGERS.items()}
        settings = self.repo.for_society(society_id, lock=True)
        old = None
        if settings is None:
            settings = ShiftingSettings(society_id=society_id)
            self.db.add(settings)
        else:
            old = {"inward_amount": str(settings.inward_amount), "outward_amount": str(settings.outward_amount)}
        settings.inward_amount, settings.outward_amount = data["inward_amount"], data["outward_amount"]
        settings.inward_ledger_id, settings.outward_ledger_id = ledgers[INWARD].id, ledgers[OUTWARD].id
        settings.gst_enabled, settings.updated_by = False, user.id
        self.db.flush()
        AuditService.log(db=self.db, action=AuditAction.UPDATE if old else AuditAction.CREATE, module="shifting",
                         entity_id=str(settings.id), entity_type="ShiftingSettings", user=user, request=request,
                         old_values=old, commit=False,
                         new_values={"inward_amount": str(settings.inward_amount),
                                     "outward_amount": str(settings.outward_amount),
                                     "inward_ledger": ledgers[INWARD].name, "outward_ledger": ledgers[OUTWARD].name})
        self.db.commit()
        self.db.refresh(settings)
        return settings

    def _find_group(self, society_id: UUID):
        q = self.db.query(AccountGroup).filter(AccountGroup.society_id == society_id)
        group = (q.filter(AccountGroup.system_key == GROUP_KEY).first()
                 or q.filter(func.lower(AccountGroup.name) == GROUP_NAME.lower()).first())
        if group is not None and group.nature != "income":
            raise HTTPException(409, f"The account group '{group.name}' is not an income group. Rename it, then save "
                                     f"these settings again")
        return group

    def _find_ledger(self, society_id: UUID, group, key: str, name: str, move: bool):
        """The society's ledger for this charge if it has one already, refused if it can't be used as it is."""
        q = self.db.query(Account).filter(Account.society_id == society_id)
        account = (q.filter(Account.system_key == key).first()
                   or q.filter(func.lower(func.trim(Account.name)) == name.lower()).first())
        if account is None:
            return None
        if account.system_key not in (None, key):
            raise HTTPException(409, f"The ledger '{account.name}' is one the app already posts to for something else")
        if not account.is_active:
            raise HTTPException(409, f"The ledger '{account.name}' is closed. Reopen it in the Chart of Accounts")
        if account.group.nature != "income":
            raise HTTPException(409, f"The ledger '{account.name}' is not under an income group")
        if (group is None or account.group_id != group.id) and not move:
            raise HTTPException(409, f"The ledger '{account.name}' already exists under '{account.group.name}'. "
                                     f"Confirm that it may be moved into '{GROUP_NAME}'")
        return account

    def _group(self, society_id: UUID, group) -> AccountGroup:
        if group is None:
            group = AccountGroup(society_id=society_id, name=GROUP_NAME, nature="income", system_key=GROUP_KEY,
                                 is_system=True, sort_order=self._sort_order(society_id))
            self.db.add(group)
        else:
            group.system_key = GROUP_KEY
        self.db.flush()
        return group

    def _sort_order(self, society_id: UUID) -> int:
        """With the other income groups, after the standard ones."""
        top = self.db.query(func.max(AccountGroup.sort_order)).filter(
            AccountGroup.society_id == society_id, AccountGroup.nature == "income").scalar()
        return (top or 0) + 1

    def _ledger(self, society_id: UUID, group: AccountGroup, account, key: str, name: str, user: User) -> Account:
        if account is None:
            account = Account(society_id=society_id, group_id=group.id, name=name, system_key=key, is_system=True,
                              code=self.accounts._next_account_code(society_id, group), opening_type="cr",
                              opening_balance=0, sort_order=9000)
            self.db.add(account)
        else:
            if account.group_id != group.id:
                AuditService.log(db=self.db, action=AuditAction.UPDATE, module="accounts", entity_id=str(account.id),
                                 entity_type="Account", user=user, commit=False,
                                 old_values={"group": account.group.name}, new_values={"group": group.name})
                account.group_id = group.id
            account.system_key, account.is_system = key, True
        self.db.flush()
        return account
