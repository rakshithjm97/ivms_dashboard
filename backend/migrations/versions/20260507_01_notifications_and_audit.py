"""add notification and audit tables

Revision ID: 20260507_01
Revises:
Create Date: 2026-05-07 14:40:00
"""

from alembic import op
import sqlalchemy as sa

revision = "20260507_01"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "notifications",
        sa.Column("id", sa.String(length=50), primary_key=True),
        sa.Column("user_email", sa.String(length=255), nullable=False),
        sa.Column("category", sa.String(length=50), nullable=False, server_default="general"),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=True),
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_notifications_user_email", "notifications", ["user_email"])
    op.create_index("ix_notifications_is_read", "notifications", ["is_read"])
    op.create_index("ix_notifications_created_at", "notifications", ["created_at"])

    op.create_table(
        "notification_delivery_logs",
        sa.Column("id", sa.String(length=50), primary_key=True),
        sa.Column("channel", sa.String(length=30), nullable=False),
        sa.Column("recipient", sa.String(length=255), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=True),
        sa.Column("body_preview", sa.String(length=500), nullable=True),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("metadata_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_notification_delivery_logs_recipient", "notification_delivery_logs", ["recipient"])
    op.create_index("ix_notification_delivery_logs_created_at", "notification_delivery_logs", ["created_at"])

    op.create_table(
        "reminder_dispatch_logs",
        sa.Column("id", sa.String(length=50), primary_key=True),
        sa.Column("target_date", sa.String(length=10), nullable=False),
        sa.Column("stage", sa.String(length=30), nullable=False),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("summary_json", sa.Text(), nullable=True),
    )
    op.create_index("ix_reminder_dispatch_logs_target_date", "reminder_dispatch_logs", ["target_date"])
    op.create_index("ix_reminder_dispatch_logs_stage", "reminder_dispatch_logs", ["stage"])

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.String(length=50), primary_key=True),
        sa.Column("actor_email", sa.String(length=255), nullable=True),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("entity_type", sa.String(length=100), nullable=True),
        sa.Column("entity_id", sa.String(length=100), nullable=True),
        sa.Column("details_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_audit_logs_actor_email", "audit_logs", ["actor_email"])
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_audit_logs_created_at", table_name="audit_logs")
    op.drop_index("ix_audit_logs_action", table_name="audit_logs")
    op.drop_index("ix_audit_logs_actor_email", table_name="audit_logs")
    op.drop_table("audit_logs")

    op.drop_index("ix_reminder_dispatch_logs_stage", table_name="reminder_dispatch_logs")
    op.drop_index("ix_reminder_dispatch_logs_target_date", table_name="reminder_dispatch_logs")
    op.drop_table("reminder_dispatch_logs")

    op.drop_index("ix_notification_delivery_logs_created_at", table_name="notification_delivery_logs")
    op.drop_index("ix_notification_delivery_logs_recipient", table_name="notification_delivery_logs")
    op.drop_table("notification_delivery_logs")

    op.drop_index("ix_notifications_created_at", table_name="notifications")
    op.drop_index("ix_notifications_is_read", table_name="notifications")
    op.drop_index("ix_notifications_user_email", table_name="notifications")
    op.drop_table("notifications")
