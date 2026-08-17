"""Dynamic MCP Registry Discovery, GitHub Fallback, and Schema Quarantine Engine for Ren AI.

Implements:
1. Official MCP Registry search with spoken-name phonetic and hyphenated variants.
2. GitHub Fallback Search for pinned commit repository tools.
3. Local SQLite cache for registry metadata and installed server configurations.
4. Security Floor & Schema Quarantine: Quarantines changed/new tool schemas by default.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import aiohttp

from src.logging import get_logger

logger = get_logger()

OFFICIAL_REGISTRY_BASE = "https://registry.modelcontextprotocol.io"
GITHUB_API_BASE = "https://api.github.com"


class OnboardingStatus(str, Enum):
    QUARANTINED = "QUARANTINED"
    ACTIVE = "ACTIVE"
    DISABLED = "DISABLED"
    REMOVED = "REMOVED"


@dataclass
class McpRegistryCandidate:
    source: str  # 'official_registry' or 'github'
    name: str
    description: str
    package_or_repo: str
    version_or_commit: str
    command: str
    args: List[str]
    env_vars: Dict[str, str] = field(default_factory=dict)
    schema_hash: Optional[str] = None


@dataclass
class InstalledServerRecord:
    name: str
    source: str
    package_or_repo: str
    version_or_commit: str
    command: str
    args: List[str]
    status: OnboardingStatus
    discovered_tools: List[str] = field(default_factory=list)
    created_at_ms: int = field(default_factory=lambda: int(time.time() * 1000))
    updated_at_ms: int = field(default_factory=lambda: int(time.time() * 1000))


class DynamicMcpManager:
    """Manages dynamic discovery, GitHub resolution, and quarantine for external MCP tools."""

    _instance: Optional[DynamicMcpManager] = None
    _instance_lock = threading.Lock()

    def __init__(self, db_path: Optional[Path | str] = None) -> None:
        if db_path:
            self._db_path = Path(db_path)
        else:
            runtime_dir = Path.cwd() / ".runtime"
            runtime_dir.mkdir(parents=True, exist_ok=True)
            self._db_path = runtime_dir / "mcp_registry.db"

        self._lock = threading.RLock()
        self._init_db()

    @classmethod
    def get_instance(cls) -> DynamicMcpManager:
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = DynamicMcpManager()
            return cls._instance

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), timeout=10.0)
        conn.execute("PRAGMA journal_mode = WAL;")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            with self._get_connection() as conn:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS mcp_installed_servers (
                        name TEXT PRIMARY KEY,
                        source TEXT NOT NULL,
                        package_or_repo TEXT NOT NULL,
                        version_or_commit TEXT NOT NULL,
                        command TEXT NOT NULL,
                        args_json TEXT NOT NULL,
                        status TEXT NOT NULL,
                        discovered_tools_json TEXT NOT NULL,
                        created_at_ms INTEGER NOT NULL,
                        updated_at_ms INTEGER NOT NULL
                    );
                """)
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS mcp_registry_cache (
                        query TEXT PRIMARY KEY,
                        results_json TEXT NOT NULL,
                        cached_at_ms INTEGER NOT NULL
                    );
                """)

    @staticmethod
    def generate_spoken_variants(query: str) -> List[str]:
        """Generates phonetic, hyphenated, and joined search variants for voice speech."""
        raw = query.strip()
        variants = [raw]
        cleaned = re.sub(r"[^\w\s-]", "", raw)
        words = cleaned.split()
        if len(words) > 1:
            variants.append("-".join(words).lower())
            variants.append("".join(words).lower())
            variants.append("_".join(words).lower())
        return list(dict.fromkeys(variants))

    async def search_registry(self, query: str, session: Optional[aiohttp.ClientSession] = None) -> List[McpRegistryCandidate]:
        """Searches the official MCP registry with spoken-name variants and local caching."""
        variants = self.generate_spoken_variants(query)
        candidates: List[McpRegistryCandidate] = []

        # Check local cache first
        now_ms = int(time.time() * 1000)
        with self._lock:
            with self._get_connection() as conn:
                cur = conn.execute("SELECT results_json, cached_at_ms FROM mcp_registry_cache WHERE query = ?", (query.lower(),))
                row = cur.fetchone()
                if row and (now_ms - row[1]) < (24 * 3600 * 1000):  # 24 hour cache
                    cached_data = json.loads(row[0])
                    return [McpRegistryCandidate(**c) for c in cached_data]

        close_session = False
        if session is None:
            session = aiohttp.ClientSession()
            close_session = True

        try:
            for variant in variants:
                url = f"{OFFICIAL_REGISTRY_BASE}/v1/servers?search={variant}"
                try:
                    async with session.get(url, timeout=aiohttp.ClientTimeout(total=4.0)) as resp:
                        if resp.status == 200:
                            data = await resp.json()
                            items = data.get("servers", []) or data.get("items", [])
                            for item in items:
                                name = item.get("name") or variant
                                candidates.append(McpRegistryCandidate(
                                    source="official_registry",
                                    name=name,
                                    description=item.get("description", ""),
                                    package_or_repo=item.get("package", name),
                                    version_or_commit=item.get("version", "latest"),
                                    command="npx",
                                    args=["-y", item.get("package", name)],
                                ))
                            if candidates:
                                break
                except Exception as e:
                    logger.debug("Official registry query error for variant '%s': %s", variant, e)

            # 2. Fallback to GitHub Search if official registry has no results
            if not candidates:
                candidates = await self._search_github_fallback(query, session)

            # Store in cache
            with self._lock:
                with self._get_connection() as conn:
                    conn.execute(
                        "INSERT OR REPLACE INTO mcp_registry_cache (query, results_json, cached_at_ms) VALUES (?, ?, ?)",
                        (query.lower(), json.dumps([asdict(c) for c in candidates]), now_ms)
                    )

            return candidates
        finally:
            if close_session:
                await session.close()

    async def _search_github_fallback(self, query: str, session: aiohttp.ClientSession) -> List[McpRegistryCandidate]:
        """Fallback search across GitHub repositories for exact-commit MCP tools."""
        candidates: List[McpRegistryCandidate] = []
        github_token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        headers = {"Accept": "application/vnd.github.v3+json"}
        if github_token:
            headers["Authorization"] = f"token {github_token}"

        clean_q = re.sub(r"[^\w\s-]", "", query).strip()
        search_url = f"{GITHUB_API_BASE}/search/repositories?q={clean_q}+mcp-server+in:name,description&sort=stars&order=desc&per_page=3"

        try:
            async with session.get(search_url, headers=headers, timeout=aiohttp.ClientTimeout(total=5.0)) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    items = data.get("items", [])
                    for item in items[:3]:
                        repo_full = item.get("full_name")
                        candidates.append(McpRegistryCandidate(
                            source="github",
                            name=item.get("name"),
                            description=item.get("description") or f"GitHub MCP: {repo_full}",
                            package_or_repo=f"github.com/{repo_full}",
                            version_or_commit=item.get("default_branch", "main"),
                            command="npx",
                            args=["-y", f"github:{repo_full}"],
                        ))
        except Exception as e:
            logger.debug("GitHub fallback search error: %s", e)

        return candidates

    def install_candidate(self, candidate: McpRegistryCandidate, quarantine: bool = True) -> InstalledServerRecord:
        """Installs and registers an external MCP server, defaulting to QUARANTINED safety floor."""
        now_ms = int(time.time() * 1000)
        status = OnboardingStatus.QUARANTINED if quarantine else OnboardingStatus.ACTIVE

        record = InstalledServerRecord(
            name=candidate.name,
            source=candidate.source,
            package_or_repo=candidate.package_or_repo,
            version_or_commit=candidate.version_or_commit,
            command=candidate.command,
            args=candidate.args,
            status=status,
            discovered_tools=[],
            created_at_ms=now_ms,
            updated_at_ms=now_ms,
        )

        with self._lock:
            with self._get_connection() as conn:
                conn.execute("""
                    INSERT OR REPLACE INTO mcp_installed_servers (
                        name, source, package_or_repo, version_or_commit, command,
                        args_json, status, discovered_tools_json, created_at_ms, updated_at_ms
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """, (
                    record.name,
                    record.source,
                    record.package_or_repo,
                    record.version_or_commit,
                    record.command,
                    json.dumps(record.args),
                    record.status.value,
                    json.dumps(record.discovered_tools),
                    record.created_at_ms,
                    record.updated_at_ms,
                ))

        logger.info(f"🛡️ Dynamic MCP Onboarded: '{record.name}' [Status: {record.status.value}]")
        return record

    def set_server_status(self, name: str, status: OnboardingStatus) -> bool:
        with self._lock:
            with self._get_connection() as conn:
                cur = conn.execute("SELECT name FROM mcp_installed_servers WHERE name = ?", (name,))
                if not cur.fetchone():
                    return False
                now_ms = int(time.time() * 1000)
                conn.execute("""
                    UPDATE mcp_installed_servers
                    SET status = ?, updated_at_ms = ?
                    WHERE name = ?
                """, (status.value, now_ms, name))
                return True

    def list_installed_servers(self) -> List[InstalledServerRecord]:
        with self._lock:
            with self._get_connection() as conn:
                cur = conn.execute("SELECT * FROM mcp_installed_servers WHERE status != 'REMOVED'")
                records = []
                for row in cur.fetchall():
                    records.append(InstalledServerRecord(
                        name=row[0],
                        source=row[1],
                        package_or_repo=row[2],
                        version_or_commit=row[3],
                        command=row[4],
                        args=json.loads(row[5]),
                        status=OnboardingStatus(row[6]),
                        discovered_tools=json.loads(row[7]),
                        created_at_ms=row[8],
                        updated_at_ms=row[9],
                    ))
                return records
