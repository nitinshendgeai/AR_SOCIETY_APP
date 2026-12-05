"""Share register of a co-operative housing society: the share certificates it has issued to members (one per flat,
normally 5 shares of Rs. 50) and the nominees members have named. Certificates are never deleted: one that ends is
marked cancelled or transferred, so the register keeps its history."""
from sqlalchemy import Column, Date, ForeignKey, Index, Integer, Numeric, String, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.db.base import Base, TimestampMixin

CERT_STATUSES = ("issued", "cancelled", "transferred")
CERT_STATUS_LABELS = {"issued": "In force", "cancelled": "Cancelled", "transferred": "Transferred"}


class ShareCertificate(Base, TimestampMixin):
    __tablename__ = "share_certificates"
    # A certificate number is used once per society while the certificate is in force.
    __table_args__ = (
        Index("uq_share_cert_society_number", "society_id", "certificate_number", unique=True,
              postgresql_where=text("status = 'issued'"), sqlite_where=text("status = 'issued'")),
    )

    society_id         = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    flat_id            = Column(UUID(as_uuid=True), ForeignKey("flats.id", ondelete="RESTRICT"), nullable=False, index=True)
    holder_name        = Column(String(255), nullable=False)          # as printed on the certificate (may be joint)
    certificate_number = Column(String(30), nullable=False)
    share_count        = Column(Integer, nullable=False)
    face_value         = Column(Numeric(10, 2), nullable=False)       # Rs. per share
    distinctive_from   = Column(Integer, nullable=True)               # share numbers "from - to"
    distinctive_to     = Column(Integer, nullable=True)
    issue_date         = Column(Date, nullable=False)
    status             = Column(String(15), default="issued", nullable=False, index=True)
    ended_on           = Column(Date, nullable=True)
    ended_reason       = Column(Text, nullable=True)
    replaced_by_id     = Column(UUID(as_uuid=True), ForeignKey("share_certificates.id", ondelete="SET NULL"), nullable=True)
    remarks            = Column(Text, nullable=True)
    created_by         = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    flat = relationship("Flat")

    def __repr__(self):
        return f"<ShareCertificate {self.certificate_number}>"


class ShareNominee(Base, TimestampMixin):
    __tablename__ = "share_nominees"

    society_id      = Column(UUID(as_uuid=True), ForeignKey("societies.id", ondelete="CASCADE"), nullable=False, index=True)
    flat_id         = Column(UUID(as_uuid=True), ForeignKey("flats.id", ondelete="RESTRICT"), nullable=False, index=True)
    member_name     = Column(String(255), nullable=False)            # the member who made the nomination
    nominee_name    = Column(String(255), nullable=False)
    relationship_to_member = Column(String(60), nullable=True)       # "Spouse", "Son", ...
    share_percent   = Column(Numeric(5, 2), nullable=False)          # of the member's interest; per flat the total is at most 100
    date_of_birth   = Column(Date, nullable=True)
    guardian_name   = Column(String(255), nullable=True)             # for a minor nominee
    phone           = Column(String(20), nullable=True)
    address         = Column(Text, nullable=True)
    nomination_date = Column(Date, nullable=False)
    remarks         = Column(Text, nullable=True)
    created_by      = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    flat = relationship("Flat")

    def __repr__(self):
        return f"<ShareNominee {self.nominee_name}>"
