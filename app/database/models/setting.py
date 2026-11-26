"""Per-chat preferences for this bot."""

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.models.base import Base

PLAYLIST_FORMATS = ("m3u", "vlc", "xspf")


class Setting(Base):
    __tablename__ = "settings"
    __table_args__ = (
        CheckConstraint(
            f"playlist_format IN ({', '.join(f"'{f}'" for f in PLAYLIST_FORMATS)})",
            name="ck_settings_playlist_format",
        ),
    )

    chat_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("chats.id", ondelete="CASCADE"), primary_key=True)
    language: Mapped[str] = mapped_column(String(50), default="en", server_default="en")
    playlist_format: Mapped[str] = mapped_column(String(10), default="m3u", server_default="m3u")
    # Cleared by the database when that account is removed.
    default_account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id", ondelete="SET NULL"))
