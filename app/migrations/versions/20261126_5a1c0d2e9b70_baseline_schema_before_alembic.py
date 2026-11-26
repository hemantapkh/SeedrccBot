"""baseline schema before alembic

The tables as init_db created them before migrations were introduced. Existing
databases are stamped at this revision instead of running it (see app/migrate.py).

Revision ID: 5a1c0d2e9b70
Revises:
Create Date: 2026-11-26 19:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5a1c0d2e9b70"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("telegram_id", sa.BigInteger(), nullable=False),
        sa.Column("username", sa.String(255), nullable=True),
        sa.Column("language", sa.String(50), nullable=False),
        sa.Column("playlist_format", sa.String(10), nullable=False),
        sa.Column("default_account_id", sa.Integer(), nullable=True),
        *_timestamps(),
    )
    op.create_index("ix_users_telegram_id", "users", ["telegram_id"], unique=True)

    op.create_table(
        "accounts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seedr_account_id", sa.String(255), nullable=False),
        sa.Column("username", sa.String(255), nullable=True),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("is_premium", sa.Boolean(), nullable=False),
        sa.Column("invites_remaining", sa.Integer(), nullable=False),
        sa.Column("token", sa.Text(), nullable=False),
        sa.Column("password", sa.Text(), nullable=True),
        sa.Column("cookie", sa.Text(), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint("seedr_account_id", "user_id", name="uq_seedr_account_user"),
    )
    op.create_index("ix_accounts_user_id", "accounts", ["user_id"])

    op.create_table(
        "bot_config",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("encryption_canary", sa.Text(), nullable=True),
        *_timestamps(),
    )


def downgrade() -> None:
    op.drop_table("bot_config")
    op.drop_index("ix_accounts_user_id", table_name="accounts")
    op.drop_table("accounts")
    op.drop_index("ix_users_telegram_id", table_name="users")
    op.drop_table("users")
