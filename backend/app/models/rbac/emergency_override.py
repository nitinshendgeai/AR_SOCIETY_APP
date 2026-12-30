import enum
from sqlalchemy import Column, String, Enum, ForeignKey, DateTime, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from app.db.base import Base, TimestampMixin


class ClearanceState(str, enum.Enum):
    ACTIVE = "active"    # the override is in effect; its restoration obligation is open
    CLEARED = "cleared"  # the emergency has ended; purge/restore has converged


class EmergencyOverrideActivation(Base, TimestampMixin):
    """One emergency grant of a permission to a role, outside the normal Permission Matrix, for an urgent documented
    reason. Multiple activations may be simultaneously active (e.g. two different emergencies touching the same
    role). Every activation that grants something creates a durable RestorationObligation so the grant cannot be
    forgotten. Revision 17 §4-5, Revision 18 §9."""
    __tablename__ = "emergency_override_activations"

    role_id         = Column(UUID(as_uuid=True), ForeignKey("roles.id"), nullable=False, index=True)
    permission_id   = Column(UUID(as_uuid=True), ForeignKey("permissions.id"), nullable=False, index=True)
    reason          = Column(String(500), nullable=False)
    activated_by_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    clearance_state = Column(Enum(ClearanceState, name="clearance_state", values_callable=lambda e: [x.value for x in e]),
                             nullable=False, default=ClearanceState.ACTIVE, index=True)
    cleared_at      = Column(DateTime, nullable=True)
    cleared_by_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)


class RestorationObligation(Base, TimestampMixin):
    """A durable record that an emergency activation's grant must eventually be purged (if it wasn't already present
    through an ordinary grant) and the pre-emergency state restored. Survives process restarts; a worker sweeps for
    open obligations. Revision 17 §5, Revision 18 §9.B (the clearance-vs-delayed-purge race fix, verified live as
    CONC-07 in the Gate 2 proof-of-concept)."""
    __tablename__ = "restoration_obligations"
    __table_args__ = (UniqueConstraint("activation_id", name="uq_obligation_per_activation"),)

    activation_id = Column(UUID(as_uuid=True), ForeignKey("emergency_override_activations.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    resolved_at   = Column(DateTime, nullable=True)


class RestorationObligationActivation(Base, TimestampMixin):
    """One step in a restoration obligation's lifecycle (activation -> purge -> clearance -> restore), kept as its
    own append-only trail rather than overwriting a status column, so the exact sequence that resolved an obligation
    is always reconstructable. Revision 17 §5."""
    __tablename__ = "restoration_obligation_activations"

    obligation_id = Column(UUID(as_uuid=True), ForeignKey("restoration_obligations.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    milestone     = Column(String(50), nullable=False)
    # one of: ledger_recorded, primary_db_ingested, grant_blocking_effective, purge_in_progress,
    # purge_converged, purge_blocked — Revision 17 §4
