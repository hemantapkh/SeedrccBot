"""The chats this bot knows, and how the bot's reach into each one changed over time.

These two tables follow the schema shared by all bots, so Orbit can read any of them the
same way. Bot-specific data lives in other tables keyed by chat_id.
"""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import TIMESTAMP, BigInteger, Boolean, CheckConstraint, Computed, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database.models.base import Base


class ChatType(StrEnum):
    """Telegram's chat types, spelled as the Bot API spells them."""

    PRIVATE = "private"
    GROUP = "group"
    SUPERGROUP = "supergroup"
    CHANNEL = "channel"


class ChatStatus(StrEnum):
    """Telegram's ChatMember.status values, for the bot's membership in a chat."""

    CREATOR = "creator"
    ADMINISTRATOR = "administrator"
    MEMBER = "member"
    RESTRICTED = "restricted"
    LEFT = "left"
    KICKED = "kicked"  # in a private chat: the user blocked the bot


REACHABLE = (ChatStatus.CREATOR, ChatStatus.ADMINISTRATOR, ChatStatus.MEMBER, ChatStatus.RESTRICTED)

# The database computes chats.is_reachable with this; nothing in the app writes it.
IS_REACHABLE_SQL = f"status IN ({', '.join(f"'{s.value}'" for s in REACHABLE)}) AND unreachable_reason IS NULL"


class UnreachableReason(StrEnum):
    """Why the bot can't reach a chat when Telegram has no member status for it."""

    DEACTIVATED = "deactivated"  # the person deleted their Telegram account
    CHAT_NOT_FOUND = "chat_not_found"
    MIGRATED = "migrated"  # a group was upgraded to a supergroup (new chat id)


class StatusSource(StrEnum):
    TELEGRAM_UPDATE = "telegram_update"  # Telegram told us (bot stopped, removed, added...)
    SEND_ERROR = "send_error"  # a message to this chat failed
    USER_ACTIVITY = "user_activity"  # the chat used the bot again
    LOOKUP = "lookup"  # found by looking the chat up (app/refresh_chats.py)


def one_of(column: str, values: type[StrEnum], nullable: bool = False) -> str:
    """SQL for a CHECK constraint: the column may only hold these enum values."""
    check = f"{column} IN ({', '.join(f"'{v.value}'" for v in values)})"
    return f"{column} IS NULL OR {check}" if nullable else check


class Chat(Base):
    __tablename__ = "chats"
    __table_args__ = (
        CheckConstraint(one_of("type", ChatType), name="ck_chats_type"),
        CheckConstraint(one_of("status", ChatStatus), name="ck_chats_status"),
        CheckConstraint(
            one_of("unreachable_reason", UnreachableReason, nullable=True), name="ck_chats_unreachable_reason"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)  # Telegram chat id
    type: Mapped[str] = mapped_column(String(16), index=True)

    # Profile, as Telegram last showed it. Names for people, title for groups and channels.
    first_name: Mapped[str | None] = mapped_column(String(255))
    last_name: Mapped[str | None] = mapped_column(String(255))
    title: Mapped[str | None] = mapped_column(String(255))
    username: Mapped[str | None] = mapped_column(String(255))
    language_code: Mapped[str | None] = mapped_column(String(35))  # their Telegram app language
    is_premium: Mapped[bool | None] = mapped_column(Boolean)
    member_count: Mapped[int | None] = mapped_column(Integer)  # groups and channels
    added_by_user_id: Mapped[int | None] = mapped_column(BigInteger)  # who added the bot to a group
    profile_updated_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))

    # Reachability
    status: Mapped[str] = mapped_column(String(16), default=ChatStatus.MEMBER, server_default="member", index=True)
    status_changed_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    unreachable_reason: Mapped[str | None] = mapped_column(String(32))
    unreachable_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    migrated_to_chat_id: Mapped[int | None] = mapped_column(BigInteger)
    # Whether a message can be delivered: filter broadcasts on this.
    is_reachable: Mapped[bool] = mapped_column(Boolean, Computed(IS_REACHABLE_SQL, persisted=True), index=True)

    created_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), server_default=func.now(), index=True)
    last_active_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True), index=True)


class ChatStatusChange(Base):
    """Append-only history: one row each time a chat's reachability changes."""

    __tablename__ = "chat_status_changes"
    __table_args__ = (
        CheckConstraint(
            f"({one_of('status', ChatStatus)}) OR ({one_of('status', UnreachableReason)})",
            name="ck_chat_status_changes_status",
        ),
        CheckConstraint(one_of("source", StatusSource), name="ck_chat_status_changes_source"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer(), "sqlite"), primary_key=True)
    chat_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("chats.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(32))  # a ChatStatus or UnreachableReason value
    source: Mapped[str] = mapped_column(String(32))  # a StatusSource value
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), server_default=func.now(), index=True)
