"""Local PC presence and proactive-notification helpers."""

from .activity import ActivitySnapshot, WindowsActivityDetector
from .mail_priority import MailAssessment, MailPrioritizer

__all__ = [
    "ActivitySnapshot",
    "MailAssessment",
    "MailPrioritizer",
    "WindowsActivityDetector",
]
