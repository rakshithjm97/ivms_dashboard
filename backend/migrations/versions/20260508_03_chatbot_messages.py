"""add chatbot messages table

Revision ID: 20260508_03
Revises: 20260508_02
"""

from alembic import op
import sqlalchemy as sa

revision = "20260508_03"
down_revision = "20260508_02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chatbot_messages",
        sa.Column("id", sa.String(length=50), primary_key=True),
        sa.Column("session_id", sa.String(length=50), nullable=False),
        sa.Column("actor_email", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("metadata_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("idx_chatbot_messages_session_id", "chatbot_messages", ["session_id"])
    op.create_index("idx_chatbot_messages_actor_email", "chatbot_messages", ["actor_email"])
    op.create_index("idx_chatbot_messages_created_at", "chatbot_messages", ["created_at"])


def downgrade() -> None:
    op.drop_index("idx_chatbot_messages_created_at", table_name="chatbot_messages")
    op.drop_index("idx_chatbot_messages_actor_email", table_name="chatbot_messages")
    op.drop_index("idx_chatbot_messages_session_id", table_name="chatbot_messages")
    op.drop_table("chatbot_messages")

