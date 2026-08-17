"""Intelligent Fuzzy Contact Matching & Disambiguation Engine for Ren AI."""

from __future__ import annotations

import csv
import difflib
import json
import re
from pathlib import Path
from typing import Any

from src.logging import get_logger
from src.memory.memory_manager import MemoryManager

logger = get_logger()


class ContactMatcher:
    """Fuzzy matching, address book importer, and contact disambiguation."""

    def __init__(self) -> None:
        self.mem_manager = MemoryManager.get_instance()
        self._auto_import_local_files()

    def _auto_import_local_files(self) -> None:
        """Auto-import contacts.json or contacts.csv if present in project root."""
        root = Path.cwd()
        json_file = root / "contacts.json"
        csv_file = root / "contacts.csv"

        if json_file.exists():
            try:
                data = json.loads(json_file.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    for item in data:
                        name = item.get("name", "").strip()
                        phone = item.get("phone", "").strip()
                        if name and phone:
                            self.save_contact(name, phone)
            except Exception as e:
                logger.debug("Failed auto-importing contacts.json: %s", e)

        if csv_file.exists():
            try:
                with open(csv_file, mode="r", encoding="utf-8-sig") as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        name = row.get("name") or row.get("Name") or row.get("First Name") or ""
                        phone = row.get("phone") or row.get("Phone") or row.get("Mobile") or ""
                        if name and phone:
                            self.save_contact(name.strip(), phone.strip())
            except Exception as e:
                logger.debug("Failed auto-importing contacts.csv: %s", e)

    def save_contact(self, name: str, phone: str) -> dict[str, Any]:
        """Save contact into Mem0 persistent memory."""
        digits = "".join(c for c in phone if c.isdigit())
        clean_phone = f"+{digits}" if not phone.startswith("+") else phone
        key = f"contact_{re.sub(r'[^a-zA-Z0-9_]', '', name.lower())}"
        fact = f"Contact: {name} -> Phone: {clean_phone} ({digits})"
        return self.mem_manager.remember(
            content=fact,
            category="contacts",
            key=key,
            tags=["contact", name.lower()],
        )

    def get_all_contacts(self) -> list[dict[str, str]]:
        """List all known contacts in memory."""
        contacts = []
        memories = self.mem_manager.list_all(limit=100)
        for m in memories:
            content = m.get("content", "")
            category = m.get("category", "")
            if category == "contacts" or "contact:" in content.lower() or "phone:" in content.lower():
                # Extract name and phone
                match = re.search(r"contact:\s*([^->\n]+)\s*->\s*phone:\s*([^\(\n]+)", content, re.IGNORECASE)
                if match:
                    name = match.group(1).strip()
                    phone = match.group(2).strip()
                    contacts.append({"name": name, "phone": phone, "raw": content})
                else:
                    digits = "".join(c for c in content if c.isdigit())
                    if len(digits) >= 10:
                        contacts.append({"name": content.split("->")[0].strip(), "phone": digits, "raw": content})
        return contacts

    def resolve_contact(self, query: str) -> dict[str, Any]:
        """Intelligently match spoken/written name against contacts with fuzzy disambiguation."""
        query_clean = (query or "").strip()
        if not query_clean:
            return {"status": "unresolved", "target": "me", "phone": "me", "name": "me"}

        if query_clean.lower() in ("me", "self", "myself"):
            return {"status": "resolved", "target": "me", "phone": "me", "name": "me", "confidence": 1.0}

        # If direct WhatsApp JID (Group or User) passed
        if "@g.us" in query_clean or "@s.whatsapp.net" in query_clean:
            return {"status": "resolved", "target": query_clean, "phone": query_clean, "name": query_clean, "confidence": 1.0}

        # If direct digits passed
        digits = "".join(c for c in query_clean if c.isdigit())
        if len(digits) >= 10:
            return {"status": "resolved", "target": digits, "phone": digits, "name": query_clean, "confidence": 1.0}

        contacts = self.get_all_contacts()
        if not contacts:
            return {
                "status": "not_found",
                "target": "me",
                "name": query_clean,
                "message": f"No phone number found for '{query_clean}'. Please provide their phone number.",
            }

        # 1. Exact Match (case-insensitive)
        for c in contacts:
            if c["name"].lower() == query_clean.lower():
                c_digits = "".join(ch for ch in c["phone"] if ch.isdigit())
                return {
                    "status": "resolved",
                    "target": c_digits,
                    "phone": c["phone"],
                    "name": c["name"],
                    "confidence": 1.0,
                }

        # 2. Substring / Prefix match
        for c in contacts:
            if query_clean.lower() in c["name"].lower() or c["name"].lower() in query_clean.lower():
                c_digits = "".join(ch for ch in c["phone"] if ch.isdigit())
                return {
                    "status": "resolved",
                    "target": c_digits,
                    "phone": c["phone"],
                    "name": c["name"],
                    "confidence": 0.90,
                }

        # 3. Fuzzy Ratio Matching (handles "Sidd", "Syd", "Cid", typos)
        names = [c["name"] for c in contacts]
        matches = difflib.get_close_matches(query_clean, names, n=3, cutoff=0.55)

        if matches:
            best_name = matches[0]
            best_contact = next(c for c in contacts if c["name"] == best_name)
            ratio = difflib.SequenceMatcher(None, query_clean.lower(), best_name.lower()).ratio()
            c_digits = "".join(ch for ch in best_contact["phone"] if ch.isdigit())

            if ratio >= 0.70:
                logger.info("Fuzzy matched '%s' -> '%s' (ratio %.2f)", query_clean, best_name, ratio)
                return {
                    "status": "resolved",
                    "target": c_digits,
                    "phone": best_contact["phone"],
                    "name": best_name,
                    "confidence": ratio,
                }
            else:
                # Ambiguous match: Prompt for confirmation
                return {
                    "status": "ambiguous",
                    "target": c_digits,
                    "phone": best_contact["phone"],
                    "name": best_name,
                    "confidence": ratio,
                    "prompt": f"Did you mean {best_name} ({best_contact['phone']})?",
                }

        return {
            "status": "not_found",
            "target": "me",
            "name": query_clean,
            "message": f"Could not find '{query_clean}' in contacts. Please tell me their phone number.",
        }
