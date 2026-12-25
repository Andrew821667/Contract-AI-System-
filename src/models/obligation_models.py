"""Lawyer-confirmed contract performance obligations."""
from datetime import datetime, timezone

from sqlalchemy import (CheckConstraint, Column, Date, DateTime, ForeignKey,
                        Index, String, Text, UniqueConstraint)

from .database import Base, generate_uuid


class ContractObligation(Base):
    __tablename__ = "contract_obligations"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    contract_id = Column(String(36), ForeignKey("contracts.id", ondelete="CASCADE"),
                         nullable=False)
    owner_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"),
                      nullable=False)
    candidate_id = Column(String(64), nullable=False)
    source_anchor = Column(String(500), nullable=False)
    source_quote = Column(Text, nullable=False)
    source_fingerprint = Column(String(64), nullable=False)
    party = Column(String(255), nullable=False)
    action = Column(Text, nullable=False)
    timing_kind = Column(String(20), nullable=False)
    timing_text = Column(Text, nullable=False)
    trigger = Column(Text, nullable=True)
    event_date = Column(Date, nullable=True)
    due_date = Column(Date, nullable=True)
    status = Column(String(20), nullable=False, default="open")
    confirmed_at = Column(DateTime(timezone=True), nullable=False,
                          default=lambda: datetime.now(timezone.utc))
    closed_at = Column(DateTime(timezone=True), nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False,
                        default=lambda: datetime.now(timezone.utc),
                        onupdate=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        UniqueConstraint("owner_id", "contract_id", "candidate_id",
                         name="uq_contract_obligation_candidate"),
        CheckConstraint("status IN ('open','completed','cancelled')",
                        name="ck_contract_obligation_status"),
        CheckConstraint("timing_kind IN ('fixed','conditional','unknown')",
                        name="ck_contract_obligation_timing"),
        CheckConstraint("timing_kind != 'conditional' OR due_date IS NULL OR "
                        "(event_date IS NOT NULL AND due_date >= event_date)",
                        name="ck_contract_obligation_event_due"),
        Index("ix_contract_obligations_owner_due", "owner_id", "status", "due_date"),
        Index("ix_contract_obligations_contract", "contract_id"),
    )
