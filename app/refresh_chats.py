"""Refresh stored private chats from Telegram: names, username, premium, language and
deleted accounts. Meant to be run by hand, e.g. once to fill gaps:

    python -m app.refresh_chats --dry-run --limit 1000   # look, change nothing
    python -m app.refresh_chats                          # everything
    python -m app.refresh_chats --after 123456789        # resume after this chat id

It logs in with its own throwaway session, so it can run next to the bot. Bots can look
users up by id alone, 100 per request. Telegram can't say whether someone blocked the bot
without sending them something, so blocks are left to live updates.
"""

import argparse
import asyncio
import datetime
from collections import Counter

from sqlalchemy import select
from structlog import get_logger
from telethon import TelegramClient, errors, functions, types
from telethon.sessions import StringSession

from app.config import settings
from app.database.models import Chat, ChatType, StatusSource, UnreachableReason
from app.database.repository import ChatRepository, profile_of
from app.database.session import AsyncSessionLocal, close_db

logger = get_logger(__name__)

BATCH = 100  # users per users.getUsers call
NOT_FOUND = (errors.PeerIdInvalidError, errors.UserIdInvalidError)


async def _get_users(client: TelegramClient, ids: list[int]) -> dict[int, types.TypeUser]:
    """If one bad id fails the whole batch, ask one at a time."""
    try:
        found = await client(functions.users.GetUsersRequest([types.InputUser(i, 0) for i in ids]))
        return {u.id: u for u in found}
    except (*NOT_FOUND, errors.InputUserDeactivatedError):
        pass
    result: dict[int, types.TypeUser] = {}
    for i in ids:
        try:
            [result[i]] = await client(functions.users.GetUsersRequest([types.InputUser(i, 0)]))
        except errors.InputUserDeactivatedError:
            result[i] = types.User(id=i, deleted=True)
        except NOT_FOUND:
            pass  # counted as not resolved by the caller
    return result


async def refresh(client: TelegramClient, after: int | None, limit: int | None, dry_run: bool) -> None:
    stats: Counter = Counter()
    while limit is None or stats["checked"] < limit:
        size = BATCH if limit is None else min(BATCH, limit - stats["checked"])
        async with AsyncSessionLocal() as session:
            query = select(Chat).where(Chat.type == ChatType.PRIVATE).order_by(Chat.id).limit(size)
            if after is not None:
                query = query.where(Chat.id > after)
            rows = list((await session.scalars(query)).all())
            if not rows:
                break
            found = await _get_users(client, [r.id for r in rows])
            repo = ChatRepository(session)
            now = datetime.datetime.now(datetime.UTC)
            for row in rows:
                user = found.get(row.id)
                if not isinstance(user, types.User):  # missing or UserEmpty
                    stats["not_resolved"] += 1
                    continue
                if user.deleted:  # keep the last known name
                    stats["deleted"] += row.unreachable_reason != UnreachableReason.DEACTIVATED
                    await repo.mark_unreachable(row.id, UnreachableReason.DEACTIVATED, StatusSource.LOOKUP)
                    continue
                stats["name_filled"] += not row.first_name and bool(user.first_name)
                for key, value in profile_of(user).items():
                    setattr(row, key, value)
                row.profile_updated_at = now
                stats["updated"] += 1
            stats["checked"] += len(rows)
            after = rows[-1].id
            await (session.rollback() if dry_run else session.commit())
        if stats["checked"] % 10_000 < BATCH:
            logger.info("Refreshing chats", last_chat_id=after, **stats)
    logger.info("Chats refreshed", last_chat_id=after, dry_run=dry_run, **stats)


async def main(args: argparse.Namespace) -> None:
    client = TelegramClient(
        StringSession(),
        settings.telegram_api_id,
        settings.telegram_api_hash,
        receive_updates=False,
        flood_sleep_threshold=15 * 60,
    )
    await client.start(bot_token=settings.telegram_bot_token)  # type: ignore[misc]
    try:
        await refresh(client, args.after, args.limit, args.dry_run)
    finally:
        await client.log_out()  # drop the throwaway session from the bot's sessions
        await close_db()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--dry-run", action="store_true", help="look everything up, save nothing")
    parser.add_argument("--limit", type=int, help="stop after this many chats")
    parser.add_argument("--after", type=int, help="resume after this chat id")
    asyncio.run(main(parser.parse_args()))
