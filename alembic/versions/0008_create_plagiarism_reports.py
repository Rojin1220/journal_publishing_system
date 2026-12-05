"""Create plagiarism_reports table.

Revision ID: 0008_create_plagiarism_reports
Revises: 0007_create_notifications_email_logs_and_templates
Create Date: 2026-12-04 17:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0008_create_plagiarism_reports"
down_revision: str | Sequence[str] | None = (
    "0007_create_notifications_email_logs_and_templates"
)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "plagiarism_reports",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("manuscript_id", sa.Integer(), nullable=False),
        sa.Column("manuscript_version_id", sa.Integer(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("similarity_score", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column(
            "potential_double_submission",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column(
            "matched_sources_json",
            sa.Text(),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("checked_by_id", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["manuscript_id"],
            ["manuscripts.id"],
            name=op.f("fk_plagiarism_reports_manuscript_id_manuscripts"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["manuscript_version_id"],
            ["manuscript_versions.id"],
            name=op.f("fk_plagiarism_reports_manuscript_version_id_manuscript_versions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["checked_by_id"],
            ["users.id"],
            name=op.f("fk_plagiarism_reports_checked_by_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_plagiarism_reports")),
    )
    op.create_index(
        "ix_plagiarism_reports_manuscript_version_created",
        "plagiarism_reports",
        ["manuscript_id", "version_number", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_plagiarism_reports_manuscript_version_id"),
        "plagiarism_reports",
        ["manuscript_version_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_plagiarism_reports_manuscript_version_id"),
        table_name="plagiarism_reports",
    )
    op.drop_index(
        "ix_plagiarism_reports_manuscript_version_created",
        table_name="plagiarism_reports",
    )
    op.drop_table("plagiarism_reports")
