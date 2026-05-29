"""align password_reset_tokens with ORM (user_id, token_hash, used_at)

Revision ID: 20260508_02
Revises: 20260507_01
"""

from alembic import op
import sqlalchemy as sa

revision = "20260508_02"
down_revision = "20260507_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("ALTER TABLE password_reset_tokens ADD COLUMN IF NOT EXISTS user_id VARCHAR(50)"))
    op.execute(sa.text("ALTER TABLE password_reset_tokens ADD COLUMN IF NOT EXISTS token_hash VARCHAR(64)"))
    op.execute(
        sa.text(
            "ALTER TABLE password_reset_tokens ADD COLUMN IF NOT EXISTS used_at TIMESTAMP WITH TIME ZONE"
        )
    )
    op.execute(
        sa.text(
            """
            DO $prt_mig$
            BEGIN
              IF EXISTS (
                  SELECT 1 FROM information_schema.columns
                  WHERE table_schema = current_schema()
                    AND table_name = 'password_reset_tokens'
                    AND column_name = 'email'
              ) THEN
                UPDATE password_reset_tokens AS prt
                SET user_id = u.id
                FROM users_table AS u
                WHERE prt.user_id IS NULL
                  AND prt.email IS NOT NULL
                  AND LOWER(TRIM(prt.email)) = LOWER(TRIM(u.email));
              END IF;
            END
            $prt_mig$;
            """
        )
    )
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS ix_password_reset_tokens_user_id ON password_reset_tokens(user_id)"
        )
    )


def downgrade() -> None:
    pass
