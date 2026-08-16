"""Local-only email priority scoring and privacy-safe spoken summaries."""

from __future__ import annotations

import re
from dataclasses import dataclass
from email.utils import parseaddr


@dataclass(frozen=True)
class MailAssessment:
    priority: str
    score: float
    sender_name: str
    subject: str
    summary: str
    reasons: tuple[str, ...]


class MailPrioritizer:
    """A deterministic classifier that never sends email text to a model."""

    _ULTRA_URGENT_PATTERNS = (
        (r"\b(?:otp|one[- ]time password|verification code|security code|login verification|passcode)\b", 6.0, "OTP verification code"),
        (r"\b(?:payment failed|card declined|subscription cancelled|account suspended|overdue notice)\b", 5.5, "payment/account critical"),
        (r"\b(?:security alert|unauthorized sign[- ]in|new login attempt|password reset requested)\b", 5.5, "security alert"),
        (r"\b(?:flight departing|gate changed|boarding now|train delayed)\b", 5.0, "travel alert"),
    )

    _EVENT_PATTERNS = (
        (r"\b(?:meeting|sync|interview|call|webinar|zoom|google meet|teams call)\b", 3.5, "meeting invitation"),
        (r"\b(?:deadline|due date|assignment due|exam date|submission)\b", 3.5, "deadline"),
        (r"\b(?:appointment|scheduled for|calendar invite|rsvp)\b", 3.0, "calendar appointment"),
    )

    _HIGH_PATTERNS = (
        (r"\burgent\b|\bimmediately\b|\btime[- ]sensitive\b", 4.0, "urgent wording"),
        (r"\baction required\b|\brequires your action\b", 4.0, "action required"),
        (r"\bmeeting (?:cancelled|canceled|changed|rescheduled)\b", 3.5, "meeting change"),
    )
    _LOW_PATTERN = re.compile(
        r"\b(newsletter|unsubscribe|promotion|sale|deal|digest|weekly update|"
        r"recommended for you|social notification|marketing)\b",
        re.IGNORECASE,
    )
    _SENSITIVE_CONTEXT = re.compile(
        r"(?i)\b(otp|one[- ]time password|verification code|security code|passcode|pin)"
        r"(\s*(?:is|:|-)?\s*)[A-Z0-9-]{4,12}\b"
    )
    _URL = re.compile(r"https?://\S+", re.IGNORECASE)

    def assess(self, message: dict) -> MailAssessment:
        sender_raw = str(message.get("from") or "Unknown sender")
        sender_name, sender_address = parseaddr(sender_raw)
        sender_name = (sender_name or sender_address.split("@")[0] or "Unknown sender")[:80]
        subject_raw = str(message.get("subject") or "(no subject)")
        body_raw = str(message.get("snippet") or "")
        combined = f"{subject_raw}\n{body_raw}"[:5000]

        score = 0.0
        reasons: list[str] = []
        is_ultra_urgent = False
        is_event = False

        # 1. Check Ultra-Urgent
        for pattern, weight, reason in self._ULTRA_URGENT_PATTERNS:
            if re.search(pattern, combined, re.IGNORECASE):
                score += weight
                reasons.append(reason)
                is_ultra_urgent = True

        # 2. Check Event / Schedule
        for pattern, weight, reason in self._EVENT_PATTERNS:
            if re.search(pattern, combined, re.IGNORECASE):
                score += weight
                reasons.append(reason)
                is_event = True

        # 3. Check General High Patterns
        for pattern, weight, reason in self._HIGH_PATTERNS:
            if re.search(pattern, combined, re.IGNORECASE):
                score += weight
                reasons.append(reason)

        if bool(message.get("important")):
            score += 2.0
            reasons.append("Gmail marked important")

        sender_folded = sender_raw.casefold()
        if any(role in sender_folded for role in ("teacher", "professor", "principal", "boss", "manager")):
            score += 2.0
            reasons.append("authority sender")

        if self._LOW_PATTERN.search(combined):
            score -= 4.0
            reasons.append("bulk or promotional wording")
            is_ultra_urgent = False
        if any(marker in sender_folded for marker in ("no-reply", "noreply", "mailer-daemon")):
            score -= 0.5

        # 3-Tier Classification
        if is_ultra_urgent and score >= 4.5:
            priority = "ultra_urgent"
        elif is_event and not any(kw in combined.lower() for kw in ("urgent", "action required", "immediately")):
            priority = "event_schedule"
        elif score >= 3.0:
            priority = "high"
        else:
            priority = "low"

        subject = self._sanitize(subject_raw)[:180]
        summary = self._summarize(body_raw)
        return MailAssessment(
            priority=priority,
            score=round(score, 1),
            sender_name=self._sanitize(sender_name)[:80],
            subject=subject,
            summary=summary,
            reasons=tuple(dict.fromkeys(reasons)),
        )

    def spoken_alert(self, account: str, assessment: MailAssessment) -> str:
        """Create a human-like, crisp voice alert for Ren to speak proactively."""
        if assessment.priority == "ultra_urgent":
            return (
                f"Harshit, urgent alert on your {account} email from {assessment.sender_name}. "
                f"Subject: {assessment.subject}. {assessment.summary}"
            ).strip()
        elif assessment.priority == "event_schedule":
            return (
                f"Ren notice: Scheduled event found in email from {assessment.sender_name}: {assessment.subject}."
            ).strip()
        return (
            f"New email from {assessment.sender_name}: {assessment.subject}."
        ).strip()

    def _summarize(self, body: str) -> str:
        cleaned = " ".join((body or "").split())
        if not cleaned or cleaned == "(no readable text body)":
            return ""
        cleaned = self._sanitize(cleaned)
        cleaned = re.split(
            r"(?i)\b(?:unsubscribe|privacy policy|view (?:this )?email in your browser)\b",
            cleaned,
            maxsplit=1,
        )[0]
        sentence = re.split(r"(?<=[.!?])\s+", cleaned, maxsplit=1)[0]
        return sentence[:220].rstrip(" ,;:-")

    def _sanitize(self, text: str) -> str:
        text = self._SENSITIVE_CONTEXT.sub(lambda m: f"{m.group(1)} [redacted]", text)
        text = self._URL.sub("a link", text)
        return " ".join(text.replace("<", " ").replace(">", " ").split())
