"""Create notifications, email_logs, and journal_email_templates tables.

Revision ID: 0007_create_notifications_email_logs_and_templates
Revises: 0006_create_editorial_decisions
Create Date: 2026-12-03 14:45:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0007_create_notifications_email_logs_and_templates"
down_revision: str | Sequence[str] | None = "0006_create_editorial_decisions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("entity_type", sa.String(length=64), nullable=True),
        sa.Column("entity_id", sa.Integer(), nullable=True),
        sa.Column(
            "is_read",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_notifications_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notifications")),
    )
    op.create_index(
        "ix_notifications_user_read_created",
        "notifications",
        ["user_id", "is_read", "created_at"],
        unique=False,
    )

    op.create_table(
        "email_logs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("recipient_email", sa.String(length=255), nullable=False),
        sa.Column("subject", sa.String(length=500), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_email_logs")),
    )
    op.create_index(
        op.f("ix_email_logs_recipient_email"),
        "email_logs",
        ["recipient_email"],
        unique=False,
    )
    op.create_index(
        op.f("ix_email_logs_created_at"),
        "email_logs",
        ["created_at"],
        unique=False,
    )

    op.create_table(
        "journal_email_templates",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("journal_id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("subject_template", sa.String(length=500), nullable=False),
        sa.Column("body_template", sa.Text(), nullable=False),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.true(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["journal_id"],
            ["journals.id"],
            name=op.f("fk_journal_email_templates_journal_id_journals"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_journal_email_templates")),
        sa.UniqueConstraint(
            "journal_id",
            "event_type",
            name="uq_journal_email_templates_journal_event",
        ),
    )
    op.create_index(
        op.f("ix_journal_email_templates_journal_id"),
        "journal_email_templates",
        ["journal_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_journal_email_templates_journal_id"),
        table_name="journal_email_templates",
    )
    op.drop_table("journal_email_templates")

    op.drop_index(op.f("ix_email_logs_created_at"), table_name="email_logs")
    op.drop_index(op.f("ix_email_logs_recipient_email"), table_name="email_logs")
    op.drop_table("email_logs")

    op.drop_index("ix_notifications_user_read_created", table_name="notifications")
    op.drop_table("notifications")
