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

    _HIGH_PATTERNS = (
        (r"\burgent\b|\bimmediately\b|\btime[- ]sensitive\b", 4.0, "urgent wording"),
        (r"\baction required\b|\brequires your action\b", 4.0, "action required"),
        (r"\bsecurity alert\b|\bnew sign[- ]in\b|\blogin attempt\b|\baccount locked\b", 4.0, "security alert"),
        (r"\bpayment failed\b|\boverdue\b|\bpast due\b|\bcard declined\b", 3.5, "payment issue"),
        (r"\bdue today\b|\bdeadline\b|\bfinal reminder\b", 3.0, "deadline"),
        (r"\bmeeting (?:cancelled|canceled|changed|rescheduled)\b", 3.0, "meeting change"),
        (r"\binterview\b|\bexam\b|\bassignment due\b", 2.5, "school or career timing"),
    )
    _LOW_PATTERN = re.compile(
        r"\b(newsletter|unsubscribe|promotion|sale|deal|digest|weekly update|"
        r"recommended for you|social notification)\b",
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
        if bool(message.get("important")):
            score += 2.0
            reasons.append("Gmail marked important")

        for pattern, weight, reason in self._HIGH_PATTERNS:
            if re.search(pattern, combined, re.IGNORECASE):
                score += weight
                reasons.append(reason)

        sender_folded = sender_raw.casefold()
        if any(role in sender_folded for role in ("teacher", "professor", "principal", "registrar")):
            score += 1.5
            reasons.append("school authority sender")

        if self._LOW_PATTERN.search(combined):
            score -= 4.0
            reasons.append("bulk or promotional wording")
        if any(marker in sender_folded for marker in ("no-reply", "noreply", "mailer-daemon")):
            score -= 0.5

        priority = "high" if score >= 3.0 else "low"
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
        detail = f" Summary: {assessment.summary}" if assessment.summary else ""
        return (
            f"Ren alert. High priority email on your {account} account from "
            f"{assessment.sender_name}. Subject: {assessment.subject}.{detail} "
            "Say Ren and ask me to read the email if you want more details."
        )[:620]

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
