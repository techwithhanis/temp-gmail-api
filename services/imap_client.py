"""IMAP inbox reader and manager for Gmail using imap-tools."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from imap_tools import AND, MailBox


class ImapConfigError(RuntimeError):
    """Raised when Gmail IMAP credentials are missing or invalid."""


@dataclass(frozen=True)
class ImapSettings:
    """Connection settings for Gmail IMAP."""

    host: str
    email: str
    app_password: str
    folder: str = "INBOX"

    def validate(self) -> None:
        if not self.email or not self.app_password:
            raise ImapConfigError(
                "GMAIL_EMAIL and GMAIL_APP_PASSWORD must be configured in .env."
            )


def _serialize_message(msg: Any, include_html: bool = False) -> Dict[str, Any]:
    """Convert an imap-tools MailMessage object into a JSON-safe dictionary."""
    payload: Dict[str, Any] = {
        "uid": msg.uid,
        "subject": msg.subject or "(No Subject)",
        "from": msg.from_,
        "to": list(msg.to or ()),
        "date": msg.date.isoformat() if msg.date else None,
        "text": (msg.text or "").strip(),
        "seen": "\\Seen" in (msg.flags or ()),
    }
    if include_html:
        payload["html"] = msg.html or ""
    return payload


class GmailImapService:
    """Wrapper around imap-tools MailBox for reading and deleting Gmail messages."""

    def __init__(self, settings: ImapSettings) -> None:
        self.settings = settings

    def _connect(self) -> MailBox:
        self.settings.validate()
        mailbox = MailBox(self.settings.host)
        return mailbox.login(
            self.settings.email,
            self.settings.app_password,
            initial_folder=self.settings.folder,
        )

    def list_messages(
        self,
        limit: int = 20,
        to_filter: Optional[str] = None,
        from_filter: Optional[str] = None,
        unread_only: bool = False,
        include_html: bool = False,
    ) -> List[Dict[str, Any]]:
        """Fetch recent emails matching optional filters."""
        capped_limit = max(1, min(limit, 100))
        criteria_kwargs: Dict[str, Any] = {}
        if to_filter:
            criteria_kwargs["to"] = to_filter.strip()
        if from_filter:
            criteria_kwargs["from_"] = from_filter.strip()
        if unread_only:
            criteria_kwargs["seen"] = False

        criteria = AND(**criteria_kwargs) if criteria_kwargs else "ALL"

        with self._connect() as mailbox:
            messages = mailbox.fetch(
                criteria,
                limit=capped_limit,
                reverse=True,
                mark_seen=False,
            )
            return [_serialize_message(m, include_html=include_html) for m in messages]

    def get_message(self, uid: str, include_html: bool = True) -> Optional[Dict[str, Any]]:
        """Fetch a single email by UID."""
        clean_uid = (uid or "").strip()
        if not clean_uid:
            return None

        with self._connect() as mailbox:
            results = list(
                mailbox.fetch(AND(uid=clean_uid), limit=1, mark_seen=False)
            )
            if not results:
                return None
            return _serialize_message(results[0], include_html=include_html)

    def delete_message(self, uid: str) -> bool:
        """Delete a single email by UID. Returns True if found and deleted."""
        clean_uid = (uid or "").strip()
        if not clean_uid:
            return False

        with self._connect() as mailbox:
            existing = list(
                mailbox.fetch(AND(uid=clean_uid), limit=1, headers_only=True, mark_seen=False)
            )
            if not existing:
                return False
            mailbox.delete([clean_uid])
            return True
