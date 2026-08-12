"""Read-only Gmail IMAP tools backed by the OS credential vault."""

from .register import register_gmail_tools
from .service import GmailService, WindowsCredentialStore

__all__ = ["GmailService", "WindowsCredentialStore", "register_gmail_tools"]
