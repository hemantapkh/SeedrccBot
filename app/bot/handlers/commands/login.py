"""Login command handler."""

from telethon import events

from app.bot.decorators import setup_handler
from app.bot.views.login_view import render_login_message
from app.database.models import Setting
from app.utils.language import Translator


@setup_handler()
async def login_handler(
    event: events.NewMessage.Event | events.CallbackQuery.Event, user_settings: Setting, translator: Translator
):
    """Handle both /login command and login callback."""
    view = render_login_message(translator)

    if isinstance(event, events.CallbackQuery.Event):
        await event.edit(view.message, buttons=view.buttons, link_preview=False)
    else:
        await event.respond(view.message, buttons=view.buttons, link_preview=False)
