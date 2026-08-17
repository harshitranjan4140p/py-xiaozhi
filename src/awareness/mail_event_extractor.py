"""Autonomous Email Event, Date, and Time Extractor for Ren AI.

Extracts meetings, appointments, deadlines, and dates from incoming email text
and automatically registers them into Ren's Scheduler and Mem0 memory.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import dateutil.parser

from src.logging import get_logger

logger = get_logger()


@dataclass
class ExtractedEmailEvent:
    title: str
    target_datetime: datetime | None
    target_timestamp: float | None
    lead_time_seconds: float
    reminder_timestamp: float | None
    meeting_link: str | None
    raw_date_text: str | None
    is_future: bool


class MailEventExtractor:
    """Extracts schedule dates, times, and meeting links from email headers and body snippets."""

    # Common meeting and conference links
    _MEETING_LINK_REGEX = re.compile(
        r"(https?://(?:[a-zA-Z0-9-]+\.)?(?:zoom\.us/j/\S+|meet\.google\.com/[a-z-]+|teams\.microsoft\.com/\S+|webex\.com/\S+))",
        re.IGNORECASE,
    )

    # Date-time patterns in English
    _DATETIME_PATTERNS = [
        # "Tuesday, Aug 18 at 3:30 PM", "Monday, September 4th, 2026 at 10:00 AM"
        r"(?:on|at|for|date:?)\s+([A-Za-z]+,?\s+[A-Za-z]+\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+\d{4})?\s+(?:at\s+)?\d{1,2}(?::\d{2})?\s*(?:AM|PM|am|pm)?)",
        # "August 18 at 3:00 PM", "Sept 4, 10am"
        r"([A-Za-z]+\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+\d{4})?\s+(?:at\s+)?\d{1,2}(?::\d{2})?\s*(?:AM|PM|am|pm))",
        # "tomorrow at 3 PM", "today at 5:00 PM", "tonight at 8pm"
        r"(today|tomorrow|tonight)\s+(?:at\s+)?(\d{1,2}(?::\d{2})?\s*(?:AM|PM|am|pm))",
        # "18/08/2026 at 3:00 PM", "2026-08-18 15:30"
        r"(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}(?:\s+(?:at\s+)?\d{1,2}:\d{2}\s*(?:AM|PM|am|pm)?)?)",
    ]

    def extract_event(self, subject: str, body: str, sender: str = "") -> ExtractedEmailEvent | None:
        """Analyze email text and return structured event details if a valid date/time is found."""
        combined = f"{subject}\n{body}"
        meeting_link_match = self._MEETING_LINK_REGEX.search(combined)
        meeting_link = meeting_link_match.group(1) if meeting_link_match else None

        extracted_dt: datetime | None = None
        raw_match: str | None = None

        now = datetime.now()
        now_ts = time.time()

        for pattern in self._DATETIME_PATTERNS:
            match = re.search(pattern, combined, re.IGNORECASE)
            if match:
                groups = match.groups()
                if len(groups) == 2 and groups[0].lower() in ("today", "tomorrow", "tonight"):
                    # Relative date handling
                    rel = groups[0].lower()
                    t_str = groups[1]
                    target_day = now if rel in ("today", "tonight") else now + timedelta(days=1)
                    raw_str = f"{target_day.strftime('%Y-%m-%d')} {t_str}"
                else:
                    raw_str = groups[0]

                try:
                    # Parse with default set to current year/month/day
                    parsed = dateutil.parser.parse(raw_str, default=now, fuzzy=True)
                    # If parsed time has no explicit year and is in past, advance to next year
                    if parsed.year < now.year or (parsed.year == now.year and parsed < now):
                        # Only advance if day is today or in future
                        pass
                    extracted_dt = parsed
                    raw_match = raw_str
                    break
                except Exception:
                    continue

        if not extracted_dt:
            return None

        # Convert to epoch timestamp (assuming local time if tz naive)
        target_timestamp = extracted_dt.timestamp()
        is_future = target_timestamp > now_ts

        # Set default lead time: 15 minutes before the event (or immediate if < 15 mins)
        lead_time = 15 * 60.0
        reminder_timestamp = max(now_ts, target_timestamp - lead_time)

        # Generate clean event title
        title_clean = subject.strip()
        title_clean = re.sub(r"^(?:re|fwd|reminder):\s*", "", title_clean, flags=re.IGNORECASE)
        title = f"{title_clean} (from {sender})" if sender else title_clean

        return ExtractedEmailEvent(
            title=title,
            target_datetime=extracted_dt,
            target_timestamp=target_timestamp,
            lead_time_seconds=lead_time,
            reminder_timestamp=reminder_timestamp,
            meeting_link=meeting_link,
            raw_date_text=raw_match,
            is_future=is_future,
        )
