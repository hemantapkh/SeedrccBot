"""Active downloads command handler."""

from seedrcc import AsyncSeedr
from telethon import events

from app.bot.decorators import setup_handler
from app.bot.views.active_downloads_view import (
    render_download_menu,
    render_download_status,
    render_no_downloads_message,
)
from app.bot.views.shared_view import render_processing_message
from app.database.models import Setting
from app.utils.language import Translator


@setup_handler(require_auth=True)
async def active_handler(
    event: events.NewMessage.Event,
    user_settings: Setting,
    translator: Translator,
    seedr_client: AsyncSeedr,
):
    processing_view = render_processing_message(translator)
    status_message = await event.respond(processing_view.message)

    contents = await seedr_client.list_contents()

    active_downloads = []
    if contents.torrents:
        active_downloads = [t for t in contents.torrents]

    if not active_downloads:
        view = render_no_downloads_message(translator)
        await status_message.edit(view.message, buttons=view.buttons)
        return

    # View based on number of downloads
    if len(active_downloads) > 1:
        view = render_download_menu(active_downloads, translator)
    else:
        view = render_download_status(active_downloads[0], translator)

    await status_message.edit(view.message, buttons=view.buttons)
