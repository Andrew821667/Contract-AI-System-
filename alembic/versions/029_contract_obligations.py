"""Add confirmed performance obligations, separate from approval SLA.

Revision ID: 029_contract_obligations
Revises: 028_template_owner
Create Date: 2026-12-25
"""
from alembic import op
import sqlalchemy as sa

revision = "029_contract_obligations"
down_revision = "028_template_owner"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "contract_obligations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("contract_id", sa.String(36),
                  sa.ForeignKey("contracts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("owner_id", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("candidate_id", sa.String(64), nullable=False),
        sa.Column("source_anchor", sa.String(500), nullable=False),
        sa.Column("source_quote", sa.Text(), nullable=False),
        sa.Column("source_fingerprint", sa.String(64), nullable=False),
        sa.Column("party", sa.String(255), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("timing_kind", sa.String(20), nullable=False),
        sa.Column("timing_text", sa.Text(), nullable=False),
        sa.Column("trigger", sa.Text()),
        sa.Column("event_date", sa.Date()),
        sa.Column("due_date", sa.Date()),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("owner_id", "contract_id", "candidate_id",
                            name="uq_contract_obligation_candidate"),
        sa.CheckConstraint("status IN ('open','completed','cancelled')",
                           name="ck_contract_obligation_status"),
        sa.CheckConstraint("timing_kind IN ('fixed','conditional','unknown')",
                           name="ck_contract_obligation_timing"),
        sa.CheckConstraint("timing_kind != 'conditional' OR due_date IS NULL OR "
                           "(event_date IS NOT NULL AND due_date >= event_date)",
                           name="ck_contract_obligation_event_due"),
    )
    op.create_index("ix_contract_obligations_owner_due", "contract_obligations",
                    ["owner_id", "status", "due_date"])
    op.create_index("ix_contract_obligations_contract", "contract_obligations",
                    ["contract_id"])


def downgrade() -> None:
    op.drop_index("ix_contract_obligations_contract", "contract_obligations")
    op.drop_index("ix_contract_obligations_owner_due", "contract_obligations")
    op.drop_table("contract_obligations")
