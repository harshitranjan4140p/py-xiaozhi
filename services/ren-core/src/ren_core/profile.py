from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any

from .database import Database


class UserProfileService:
    CATEGORIES = {
        "profile", "vocabulary", "preferences", "projects", "routines", "boundaries"
    }

    def __init__(self, db: Database) -> None:
        self.db = db

    async def list(self, category: str = "") -> dict[str, Any]:
        if category and category not in self.CATEGORIES:
            raise ValueError(f"Unknown profile category: {category}")
        where = "WHERE status='active'"
        params: tuple[Any, ...] = ()
        if category:
            where += " AND category=?"
            params = (category,)
        rows = await self.db.fetch_all(
            f"SELECT * FROM user_profile_entries {where} ORDER BY category, key", params
        )
        entries = [self._view(row) for row in rows]
        return {
            "schema": sorted(self.CATEGORIES),
            "entries": entries,
            "privacy": "explicit-or-confirmed facts only; no background audio or screen contents",
        }

    async def set(
        self, category: str, key: str, value: str, *, aliases: list[str] | None = None,
        actor: str = "user", source: str = "explicit-user", confirmed: bool = True,
        expires_at: str | None = None,
    ) -> dict[str, Any]:
        category = category.strip().casefold()
        if category not in self.CATEGORIES:
            raise ValueError(f"category must be one of: {', '.join(sorted(self.CATEGORIES))}")
        key = re.sub(r"[^a-z0-9_.-]+", ".", key.strip().casefold()).strip(".")[:120]
        value = " ".join(value.strip().split())[:4000]
        if not key or not value:
            raise ValueError("profile key and value are required")
        if not confirmed:
            raise PermissionError("profile facts require explicit confirmation")
        clean_aliases = []
        for alias in aliases or []:
            alias = " ".join(str(alias).strip().split())[:160]
            if alias and alias.casefold() != value.casefold() and alias not in clean_aliases:
                clean_aliases.append(alias)
        previous = await self.db.fetch_one(
            "SELECT * FROM user_profile_entries WHERE category=? AND key=?", (category, key)
        )
        now = datetime.now(UTC).isoformat()
        version = int(previous["version"]) + 1 if previous else 1
        snapshot = self._view(previous) if previous else {}
        await self.db.transaction([
            (
                """INSERT INTO user_profile_entries(
                       category,key,value,aliases_json,confirmed,source,status,version,
                       expires_at,created_at,updated_at
                   ) VALUES(?,?,?,?,?,?,'active',?,?,?,?)
                   ON CONFLICT(category,key) DO UPDATE SET
                       value=excluded.value, aliases_json=excluded.aliases_json,
                       confirmed=excluded.confirmed, source=excluded.source,
                       status='active', version=excluded.version,
                       expires_at=excluded.expires_at, updated_at=excluded.updated_at""",
                (category, key, value, json.dumps(clean_aliases, ensure_ascii=False), 1,
                 source, version, expires_at, previous["created_at"] if previous else now, now),
            ),
            (
                """INSERT INTO user_profile_revisions(
                       category,key,action,snapshot_json,actor,created_at
                   ) VALUES(?,?,?,?,?,?)""",
                (category, key, "replace" if previous else "create",
                 json.dumps(snapshot, ensure_ascii=False), actor, now),
            ),
        ])
        await self.db.audit(actor, "profile.updated", f"{category}.{key}", {"version": version})
        row = await self.db.fetch_one(
            "SELECT * FROM user_profile_entries WHERE category=? AND key=?", (category, key)
        )
        return self._view(row)

    async def remove(self, category: str, key: str, *, actor: str = "user") -> bool:
        previous = await self.db.fetch_one(
            "SELECT * FROM user_profile_entries WHERE category=? AND key=? AND status='active'",
            (category, key),
        )
        if previous is None:
            return False
        now = datetime.now(UTC).isoformat()
        await self.db.transaction([
            ("UPDATE user_profile_entries SET status='removed',updated_at=? WHERE category=? AND key=?",
             (now, category, key)),
            ("INSERT INTO user_profile_revisions(category,key,action,snapshot_json,actor,created_at) VALUES(?,?,'remove',?,?,?)",
             (category, key, json.dumps(self._view(previous), ensure_ascii=False), actor, now)),
        ])
        await self.db.audit(actor, "profile.removed", f"{category}.{key}", {})
        return True

    async def normalize_transcript(self, text: str) -> tuple[str, list[str]]:
        rows = await self.db.fetch_all(
            "SELECT value,aliases_json FROM user_profile_entries WHERE category='vocabulary' AND status='active'"
        )
        normalized = text
        applied: list[str] = []
        for row in rows:
            preferred = str(row["value"])
            for alias in json.loads(row["aliases_json"] or "[]"):
                replaced = re.sub(
                    rf"(?<!\w){re.escape(str(alias))}(?!\w)", preferred, normalized,
                    flags=re.IGNORECASE,
                )
                if replaced != normalized:
                    applied.append(str(alias))
                    normalized = replaced
        return normalized, applied

    async def record_speech_metric(self, metric: dict[str, Any]) -> None:
        await self.db.execute(
            """INSERT INTO speech_metrics(
                   accepted,provider,language,confidence,latency_ms,normalized,wake_variant,created_at
               ) VALUES(?,?,?,?,?,?,?,?)""",
            (int(bool(metric.get("accepted"))), str(metric.get("provider") or "unknown")[:80],
             str(metric.get("language") or "unknown")[:40], metric.get("confidence"),
             metric.get("latency_ms"), int(bool(metric.get("normalized"))),
             str(metric.get("wake_variant") or "")[:40], datetime.now(UTC).isoformat()),
        )

    async def speech_diagnostics(self) -> dict[str, Any]:
        totals = await self.db.fetch_one(
            """SELECT COUNT(*) AS turns, SUM(accepted) AS accepted,
                      SUM(CASE WHEN accepted=0 THEN 1 ELSE 0 END) AS ignored,
                      SUM(normalized) AS normalized, AVG(confidence) AS avg_confidence,
                      AVG(latency_ms) AS avg_latency_ms
               FROM speech_metrics"""
        ) or {}
        languages = await self.db.fetch_all(
            "SELECT language,COUNT(*) AS turns FROM speech_metrics GROUP BY language ORDER BY turns DESC"
        )
        return {**totals, "languages": languages, "retains_raw_audio": False, "retains_transcripts": False}

    @staticmethod
    def _view(row: dict[str, Any] | None) -> dict[str, Any]:
        if row is None:
            return {}
        result = dict(row)
        result["aliases"] = json.loads(result.pop("aliases_json") or "[]")
        result["confirmed"] = bool(result["confirmed"])
        return result
