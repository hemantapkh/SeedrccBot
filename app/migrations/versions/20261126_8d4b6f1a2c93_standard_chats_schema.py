"""standard chats schema

Splits users into the shared `chats` table (identity, profile, reachability) and this
bot's `settings`, keys everything by the Telegram chat id, and adds the reachability
history table. Seedr accounts now point at chats.id instead of the old users.id.

Values in CHECK constraints are written out on purpose: a migration is a snapshot and
must not change when the Python enums do.

Revision ID: 8d4b6f1a2c93
Revises: 5a1c0d2e9b70
Create Date: 2026-11-26 19:05:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8d4b6f1a2c93"
down_revision: str | Sequence[str] | None = "5a1c0d2e9b70"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TYPES = "'private', 'group', 'supergroup', 'channel'"
STATUSES = "'creator', 'administrator', 'member', 'restricted', 'left', 'kicked'"
REASONS = "'deactivated', 'chat_not_found', 'migrated'"
SOURCES = "'telegram_update', 'send_error', 'user_activity', 'lookup'"
PLAYLIST_FORMATS = "'m3u', 'vlc', 'xspf'"
NOW = sa.text("CURRENT_TIMESTAMP")
IS_REACHABLE = "status IN ('creator', 'administrator', 'member', 'restricted') AND unreachable_reason IS NULL"


def _tz() -> sa.TIMESTAMP:
    return sa.TIMESTAMP(timezone=True)


def upgrade() -> None:
    op.create_table(
        "chats",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("type", sa.String(16), nullable=False),
        sa.Column("first_name", sa.String(255)),
        sa.Column("last_name", sa.String(255)),
        sa.Column("title", sa.String(255)),
        sa.Column("username", sa.String(255)),
        sa.Column("language_code", sa.String(35)),
        sa.Column("is_premium", sa.Boolean()),
        sa.Column("member_count", sa.Integer()),
        sa.Column("added_by_user_id", sa.BigInteger()),
        sa.Column("profile_updated_at", _tz()),
        sa.Column("status", sa.String(16), nullable=False, server_default="member"),
        sa.Column("status_changed_at", _tz()),
        sa.Column("unreachable_reason", sa.String(32)),
        sa.Column("unreachable_at", _tz()),
        sa.Column("migrated_to_chat_id", sa.BigInteger()),
        sa.Column("is_reachable", sa.Boolean(), sa.Computed(IS_REACHABLE, persisted=True)),
        sa.Column("created_at", _tz(), nullable=False, server_default=NOW),
        sa.Column("last_active_at", _tz()),
        sa.CheckConstraint(f"type IN ({TYPES})", name="ck_chats_type"),
        sa.CheckConstraint(f"status IN ({STATUSES})", name="ck_chats_status"),
        sa.CheckConstraint(
            f"unreachable_reason IS NULL OR unreachable_reason IN ({REASONS})", name="ck_chats_unreachable_reason"
        ),
    )
    for column in ("type", "status", "is_reachable", "created_at", "last_active_at"):
        op.create_index(f"ix_chats_{column}", "chats", [column])

    op.create_table(
        "chat_status_changes",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("chat_id", sa.BigInteger(), sa.ForeignKey("chats.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("created_at", _tz(), nullable=False, server_default=NOW),
        sa.CheckConstraint(f"status IN ({STATUSES}, {REASONS})", name="ck_chat_status_changes_status"),
        sa.CheckConstraint(f"source IN ({SOURCES})", name="ck_chat_status_changes_source"),
    )
    op.create_index("ix_chat_status_changes_chat_id", "chat_status_changes", ["chat_id"])
    op.create_index("ix_chat_status_changes_created_at", "chat_status_changes", ["created_at"])

    # Everyone so far came through a private chat. updated_at is the last time they changed
    # something, the best record of activity there is.
    op.execute(
        "INSERT INTO chats (id, type, username, status, created_at, last_active_at) "
        "SELECT telegram_id, 'private', username, 'member', created_at, updated_at FROM users"
    )

    op.create_table(
        "settings",
        sa.Column("chat_id", sa.BigInteger(), sa.ForeignKey("chats.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("language", sa.String(50), nullable=False, server_default="en"),
        sa.Column("playlist_format", sa.String(10), nullable=False, server_default="m3u"),
        sa.Column("default_account_id", sa.Integer(), sa.ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True),
        sa.CheckConstraint(f"playlist_format IN ({PLAYLIST_FORMATS})", name="ck_settings_playlist_format"),
    )
    # 'xpf' was an old misspelling of 'xspf'; anything else unknown falls back to the default.
    op.execute(
        "INSERT INTO settings (chat_id, language, playlist_format, default_account_id) "
        "SELECT telegram_id, language, "
        "CASE WHEN playlist_format IN ('m3u', 'vlc', 'xspf') THEN playlist_format "
        "WHEN playlist_format = 'xpf' THEN 'xspf' ELSE 'm3u' END, "
        "default_account_id FROM users"
    )

    op.add_column("accounts", sa.Column("chat_id", sa.BigInteger(), nullable=True))
    op.execute("UPDATE accounts SET chat_id = (SELECT u.telegram_id FROM users u WHERE u.id = accounts.user_id)")
    if op.get_bind().dialect.name != "sqlite":  # SQLite drops it with the column (batch copy)
        op.drop_constraint("accounts_user_id_fkey", "accounts", type_="foreignkey")
    with op.batch_alter_table("accounts") as batch_op:
        batch_op.drop_constraint("uq_seedr_account_user", type_="unique")
        batch_op.drop_index("ix_accounts_user_id")
        batch_op.drop_column("user_id")
        batch_op.alter_column("chat_id", existing_type=sa.BigInteger(), nullable=False)
        batch_op.create_foreign_key("fk_accounts_chat_id_chats", "chats", ["chat_id"], ["id"], ondelete="CASCADE")
        batch_op.create_index("ix_accounts_chat_id", ["chat_id"])
        batch_op.create_unique_constraint("uq_accounts_seedr_account_chat", ["seedr_account_id", "chat_id"])
        for column in ("created_at", "updated_at"):
            batch_op.alter_column(column, existing_type=sa.DateTime(timezone=True), server_default=NOW)

    with op.batch_alter_table("bot_config") as batch_op:
        for column in ("created_at", "updated_at"):
            batch_op.alter_column(column, existing_type=sa.DateTime(timezone=True), server_default=NOW)

    op.drop_index("ix_users_telegram_id", table_name="users")
    op.drop_table("users")


def downgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("telegram_id", sa.BigInteger(), nullable=False),
        sa.Column("username", sa.String(255), nullable=True),
        sa.Column("language", sa.String(50), nullable=False),
        sa.Column("playlist_format", sa.String(10), nullable=False),
        sa.Column("default_account_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_users_telegram_id", "users", ["telegram_id"], unique=True)
    op.execute(
        "INSERT INTO users (telegram_id, username, language, playlist_format, default_account_id, "
        "created_at, updated_at) "
        "SELECT c.id, c.username, COALESCE(s.language, 'en'), COALESCE(s.playlist_format, 'm3u'), "
        "s.default_account_id, c.created_at, COALESCE(c.last_active_at, c.created_at) "
        "FROM chats c LEFT JOIN settings s ON s.chat_id = c.id WHERE c.type = 'private'"
    )

    with op.batch_alter_table("bot_config") as batch_op:
        for column in ("created_at", "updated_at"):
            batch_op.alter_column(column, existing_type=sa.DateTime(timezone=True), server_default=None)

    op.add_column("accounts", sa.Column("user_id", sa.Integer(), nullable=True))
    op.execute("UPDATE accounts SET user_id = (SELECT u.id FROM users u WHERE u.telegram_id = accounts.chat_id)")
    if op.get_bind().dialect.name != "sqlite":
        op.drop_constraint("fk_accounts_chat_id_chats", "accounts", type_="foreignkey")
    with op.batch_alter_table("accounts") as batch_op:
        batch_op.drop_constraint("uq_accounts_seedr_account_chat", type_="unique")
        batch_op.drop_index("ix_accounts_chat_id")
        batch_op.drop_column("chat_id")
        batch_op.alter_column("user_id", existing_type=sa.Integer(), nullable=False)
        batch_op.create_foreign_key("accounts_user_id_fkey", "users", ["user_id"], ["id"], ondelete="CASCADE")
        batch_op.create_index("ix_accounts_user_id", ["user_id"])
        batch_op.create_unique_constraint("uq_seedr_account_user", ["seedr_account_id", "user_id"])
        for column in ("created_at", "updated_at"):
            batch_op.alter_column(column, existing_type=sa.DateTime(timezone=True), server_default=None)

    op.drop_table("settings")
    op.drop_table("chat_status_changes")
    op.drop_table("chats")
