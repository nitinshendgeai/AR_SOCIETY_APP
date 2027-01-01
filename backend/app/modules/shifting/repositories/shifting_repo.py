from typing import List, Optional
from uuid import UUID

from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.flat import Flat
from app.modules.shifting.models.shifting import ShiftingRequest, ShiftingSettings
from app.repositories.base import BaseRepository


class ShiftingSettingsRepo(BaseRepository[ShiftingSettings]):
    def __init__(self, db: Session):
        super().__init__(ShiftingSettings, db)

    def for_society(self, society_id: UUID, lock: bool = False) -> Optional[ShiftingSettings]:
        q = self.db.query(ShiftingSettings).filter(ShiftingSettings.society_id == society_id)
        if lock:
            q = q.with_for_update().populate_existing()
        return q.first()


class ShiftingRequestRepo(BaseRepository[ShiftingRequest]):
    def __init__(self, db: Session):
        super().__init__(ShiftingRequest, db)

    def _loaded(self):
        return self.db.query(ShiftingRequest).options(
            joinedload(ShiftingRequest.flat).joinedload(Flat.wing), joinedload(ShiftingRequest.creator),
            joinedload(ShiftingRequest.decider), selectinload(ShiftingRequest.documents),
            selectinload(ShiftingRequest.payments))

    def find(self, request_id: UUID, lock: bool = False) -> Optional[ShiftingRequest]:
        if lock:        # the row alone: FOR UPDATE can't lock the joined, optional rows
            self.db.query(ShiftingRequest.id).filter(ShiftingRequest.id == request_id).with_for_update().first()
        return self._loaded().filter(ShiftingRequest.id == request_id).populate_existing().first()

    def search(self, society_id: UUID, *, status: Optional[str] = None, shifting_type: Optional[str] = None,
               flat_ids=None, skip: int = 0, limit: int = 100) -> List[ShiftingRequest]:
        q = self._loaded().filter(ShiftingRequest.society_id == society_id)
        if status:
            q = q.filter(ShiftingRequest.status == status)
        if shifting_type:
            q = q.filter(ShiftingRequest.shifting_type == shifting_type)
        if flat_ids is not None:
            q = q.filter(ShiftingRequest.flat_id.in_(flat_ids))
        return q.order_by(ShiftingRequest.created_at.desc()).offset(skip).limit(limit).all()

    def open_for(self, flat_id: UUID, shifting_type: str, statuses) -> Optional[ShiftingRequest]:
        return self.db.query(ShiftingRequest).filter(
            ShiftingRequest.flat_id == flat_id, ShiftingRequest.shifting_type == shifting_type,
            ShiftingRequest.status.in_(statuses), ShiftingRequest.reopened.is_(False)).first()
