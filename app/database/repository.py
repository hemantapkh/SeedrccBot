"""Repositories for database operations."""

import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from telethon import events
from telethon.tl import types as tl_types

from app.bot.utils.commands import set_user_commands
from app.database.models import (
    REACHABLE,
    Account,
    Chat,
    ChatStatus,
    ChatStatusChange,
    ChatType,
    Setting,
    StatusSource,
    UnreachableReason,
)
from app.utils.language import get_language_service

language_service = get_language_service()

# Activity refreshes last_active_at at most this often per chat.
TOUCH_INTERVAL = datetime.timedelta(minutes=5)


def _utcnow() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def profile_of(entity: Any) -> dict[str, Any]:
    """The chats columns Telegram's view of a user, group or channel fills in."""
    if isinstance(entity, tl_types.User):
        profile = {
            "type": ChatType.PRIVATE,
            "first_name": entity.first_name,
            "last_name": entity.last_name,
            "username": entity.username,
            "is_premium": bool(entity.premium),
        }
        if entity.lang_code:  # only sent sometimes; don't wipe a known value
            profile["language_code"] = entity.lang_code
        return profile
    if isinstance(entity, tl_types.Chat):
        return {"type": ChatType.GROUP, "title": entity.title, "member_count": entity.participants_count}
    return {  # Channel: a supergroup or a broadcast channel
        "type": ChatType.SUPERGROUP if getattr(entity, "megagroup", False) else ChatType.CHANNEL,
        "title": entity.title,
        "username": getattr(entity, "username", None),
        "member_count": getattr(entity, "participants_count", None),
    }


class ChatRepository:
    """The shared chats table: who the bot knows and whether it can reach them."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def upsert(self, chat_id: int, entity: Any | None) -> Chat:
        """Create or refresh a chat from what an update shows of it, and mark it active.

        `entity` is Telethon's User/Chat/Channel; None keeps the stored profile."""
        now = _utcnow()
        chat = await self.session.get(Chat, chat_id)
        if chat is None:
            chat = Chat(id=chat_id, type=ChatType.PRIVATE, status=ChatStatus.MEMBER, created_at=now)
            self.session.add(chat)
        if entity is not None:
            for key, value in profile_of(entity).items():
                setattr(chat, key, value)
            chat.profile_updated_at = now
        last = chat.last_active_at
        if last is not None and last.tzinfo is None:  # SQLite returns naive datetimes
            last = last.replace(tzinfo=datetime.UTC)
        if last is None or now - last >= TOUCH_INTERVAL:
            chat.last_active_at = now
        self._reactivate(chat)
        await self.session.flush()
        return chat

    def _reactivate(self, chat: Chat) -> None:
        """The chat used the bot, so the bot can reach it again."""
        if chat.status not in REACHABLE:
            self._change(chat, ChatStatus.MEMBER, StatusSource.USER_ACTIVITY)
        if chat.unreachable_reason:
            chat.unreachable_reason = chat.unreachable_at = chat.migrated_to_chat_id = None

    async def set_status(self, chat_id: int, status: ChatStatus, source: StatusSource) -> None:
        """Telegram reported the bot's membership in a chat. Known chats only."""
        chat = await self.session.get(Chat, chat_id)
        if chat is None:
            return
        if chat.status != status:
            self._change(chat, status, source)
        if status in REACHABLE and chat.unreachable_reason:
            chat.unreachable_reason = chat.unreachable_at = chat.migrated_to_chat_id = None

    async def mark_unreachable(
        self, chat_id: int, reason: UnreachableReason, source: StatusSource, migrated_to: int | None = None
    ) -> None:
        """Telegram can't deliver to this chat for a reason it has no member status for."""
        chat = await self.session.get(Chat, chat_id)
        if chat is None or chat.unreachable_reason == reason:
            return
        chat.unreachable_reason = reason
        chat.unreachable_at = _utcnow()
        chat.migrated_to_chat_id = migrated_to
        self.session.add(ChatStatusChange(chat_id=chat_id, status=reason, source=source))

    def _change(self, chat: Chat, status: ChatStatus, source: StatusSource) -> None:
        chat.status = status
        chat.status_changed_at = _utcnow()
        self.session.add(ChatStatusChange(chat_id=chat.id, status=status, source=source))


class SettingRepository:
    """This bot's per-chat preferences."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_or_create(self, chat_id: int) -> Setting:
        setting = await self.session.get(Setting, chat_id)
        if setting is None:
            setting = Setting(chat_id=chat_id, language="en", playlist_format="m3u")
            self.session.add(setting)
            await self.session.flush()
        return setting

    async def update(
        self, event: events.NewMessage.Event | events.CallbackQuery.Event, chat_id: int, **kwargs
    ) -> Setting | None:
        """Update settings and refresh the chat's command menu."""
        setting = await self.session.get(Setting, chat_id)
        if not setting:
            return None

        for key, value in kwargs.items():
            if hasattr(setting, key):
                setattr(setting, key, value)

        await self.session.flush()

        await set_user_commands(
            event=event,
            translator=language_service.get_translator(setting.language),
            has_accounts=setting.default_account_id is not None,
        )
        return setting


class AccountRepository:
    """Seedr accounts linked to a chat."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_id(self, account_id: int, chat_id: int) -> Account | None:
        result = await self.session.execute(select(Account).where(Account.id == account_id, Account.chat_id == chat_id))
        return result.scalar_one_or_none()

    async def get_by_chat_id(self, chat_id: int) -> list[Account]:
        result = await self.session.execute(
            select(Account).where(Account.chat_id == chat_id).order_by(Account.created_at)
        )
        return list(result.scalars().all())

    async def get_by_seedr_account_id(self, seedr_account_id: str, chat_id: int) -> Account | None:
        result = await self.session.execute(
            select(Account).where(Account.seedr_account_id == seedr_account_id, Account.chat_id == chat_id)
        )
        return result.scalar_one_or_none()

    async def create(self, chat_id: int, seedr_account_id: str, **kwargs) -> Account:
        """Update or create an account."""
        account = await self.get_by_seedr_account_id(seedr_account_id, chat_id)
        if account:
            for key, value in kwargs.items():
                if hasattr(account, key):
                    setattr(account, key, value)
        else:
            account = Account(chat_id=chat_id, seedr_account_id=seedr_account_id, **kwargs)
            self.session.add(account)

        await self.session.flush()
        return account

    async def update_token(self, account_id: int, chat_id: int, token: str) -> Account | None:
        account = await self.get_by_id(account_id, chat_id)
        if not account:
            return None

        account.token = token
        await self.session.flush()
        return account

    async def delete(self, account_id: int, chat_id: int) -> bool:
        account = await self.get_by_id(account_id, chat_id)
        if not account:
            return False

        await self.session.delete(account)
        await self.session.flush()
        return True
