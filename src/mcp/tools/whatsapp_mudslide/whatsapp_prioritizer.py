"""Local-only WhatsApp message priority scoring, event scheduling, and privacy-safe spoken summaries."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class WhatsAppAssessment:
    priority: str  # "ultra_urgent", "event_schedule", "normal"
    score: float
    sender_name: str
    sender_phone: str
    message_text: str
    summary: str
    reasons: tuple[str, ...]


class WhatsAppPrioritizer:
    """Deterministic classifier for incoming WhatsApp messages."""

    _ULTRA_URGENT_PATTERNS = (
        (r"\b(?:urgent|immediately|emergency|asap|call me|call asap|come quick|where are you|need help|critical)\b", 5.5, "urgent distress/call wording"),
        (r"\b(?:otp|one[- ]time password|verification code|security code|passcode|pin)\b", 6.0, "OTP verification code"),
        (r"\b(?:payment failed|money required|card blocked|account suspended|transferred)\b", 5.0, "financial alert"),
        (r"\b(?:hospital|accident|police|doctor|ambulance)\b", 6.0, "medical/safety emergency"),
    )

    _EVENT_PATTERNS = (
        (r"\b(?:meet|meeting|sync|call|webinar|zoom|google meet|teams call|discord)\b", 3.5, "meeting invitation"),
        (r"\b(?:deadline|due date|assignment due|exam date|submission|project review)\b", 3.5, "deadline"),
        (r"\b(?:scheduled for|tomorrow at|tonight at|at \d{1,2}(?::\d{2})?\s*(?:am|pm)?|let's connect)\b", 3.0, "time appointment"),
    )

    _LOW_PATTERNS = (
        (r"^(?:ok|okay|k|cool|nice|lol|haha|lmao|xd|gm|gn|good morning|good night|👍|❤️|😂|🔥|🙏|🙌)$", 4.0, "casual acknowledgment/reaction"),
        (r"\b(?:forwarded|promotional deal|discount code|subscribe|sale)\b", 3.0, "broadcast or promo"),
    )

    def assess(self, message: dict[str, Any]) -> WhatsAppAssessment:
        sender_name = str(message.get("sender_name") or message.get("push_name") or "Unknown Sender").strip()
        sender_phone = str(message.get("sender_phone") or message.get("phone") or "").strip()
        text_raw = str(message.get("text") or message.get("message") or message.get("body") or "").strip()

        score = 0.0
        reasons: list[str] = []
        is_ultra_urgent = False
        is_event = False

        # 1. Check Ultra-Urgent
        for pattern, weight, reason in self._ULTRA_URGENT_PATTERNS:
            if re.search(pattern, text_raw, re.IGNORECASE):
                score += weight
                reasons.append(reason)
                is_ultra_urgent = True

        # 2. Check Event / Schedule
        for pattern, weight, reason in self._EVENT_PATTERNS:
            if re.search(pattern, text_raw, re.IGNORECASE):
                score += weight
                reasons.append(reason)
                is_event = True

        # 3. Check Low / Casual
        for pattern, weight, reason in self._LOW_PATTERNS:
            if re.search(pattern, text_raw.strip(), re.IGNORECASE):
                score -= weight
                reasons.append(reason)

        # 4. Check sender importance (e.g. Sid, Family, Boss)
        if any(vip in sender_name.lower() for vip in ("sid", "dad", "mom", "boss", "manager")):
            score += 1.0
            reasons.append("VIP contact")

        # Classification
        if is_ultra_urgent and score >= 4.5:
            priority = "ultra_urgent"
        elif is_event and not is_ultra_urgent:
            priority = "event_schedule"
        elif score >= 3.5:
            priority = "ultra_urgent"
        else:
            priority = "normal"

        summary = self._summarize(text_raw)
        return WhatsAppAssessment(
            priority=priority,
            score=round(score, 1),
            sender_name=sender_name[:60],
            sender_phone=sender_phone[:30],
            message_text=text_raw,
            summary=summary,
            reasons=tuple(dict.fromkeys(reasons)),
        )

    def spoken_alert(self, assessment: WhatsAppAssessment) -> str:
        """Create a human-like, crisp voice alert for Ren to speak proactively."""
        if assessment.priority == "ultra_urgent":
            return (
                f"Harshit, urgent WhatsApp message from {assessment.sender_name}: '{assessment.summary}'"
            ).strip()
        elif assessment.priority == "event_schedule":
            return (
                f"Ren notice: Scheduled event in WhatsApp message from {assessment.sender_name}: {assessment.summary}."
            ).strip()
        return (
            f"New WhatsApp message from {assessment.sender_name}: {assessment.summary}."
        ).strip()

    def _summarize(self, text: str) -> str:
        cleaned = " ".join(text.split())
        if not cleaned:
            return "(empty message)"
        if len(cleaned) <= 120:
            return cleaned
        return f"{cleaned[:117]}..."
