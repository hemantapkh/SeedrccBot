"""Track whether the bot can still reach each chat, from Telegram's own updates.

These handlers never stop propagation, so they don't interfere with the rest of the
handler table. Unknown chats are ignored: membership only matters for chats we store.
"""

from structlog import get_logger
from telethon.tl import types

from app.database import ChatRepository, get_session
from app.database.models import ChatStatus, StatusSource

logger = get_logger(__name__)


async def bot_stopped(update: types.UpdateBotStopped) -> None:
    """A user blocked (stopped=True) or unblocked the bot in their private chat."""
    if not isinstance(update, types.UpdateBotStopped):
        return
    try:
        async with get_session() as session:
            await ChatRepository(session).set_status(
                update.user_id,
                ChatStatus.KICKED if update.stopped else ChatStatus.MEMBER,
                StatusSource.TELEGRAM_UPDATE,
            )
    except Exception:
        logger.exception("Couldn't record a block/unblock", user_id=update.user_id)
