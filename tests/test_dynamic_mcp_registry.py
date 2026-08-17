"""Tests for Dynamic MCP Registry Discovery, GitHub Fallback, and Quarantine Engine."""

import json
import pytest
from pathlib import Path
import tempfile
import time

from src.mcp.registry import (
    DynamicMcpManager,
    McpRegistryCandidate,
    InstalledServerRecord,
    OnboardingStatus,
)


@pytest.fixture
def temp_mcp_manager(tmp_path):
    db_file = tmp_path / "test_mcp_registry.db"
    return DynamicMcpManager(db_path=db_file)


def test_spoken_variants_generation():
    variants = DynamicMcpManager.generate_spoken_variants("Chess With Claw")
    assert "Chess With Claw" in variants
    assert "chess-with-claw" in variants
    assert "chesswithclaw" in variants
    assert "chess_with_claw" in variants


def test_candidate_onboarding_and_quarantine(temp_mcp_manager):
    candidate = McpRegistryCandidate(
        source="official_registry",
        name="spotify-player",
        description="Control Spotify playback via MCP",
        package_or_repo="@modelcontextprotocol/server-spotify",
        version_or_commit="1.0.0",
        command="npx",
        args=["-y", "@modelcontextprotocol/server-spotify"],
    )

    # 1. Install should default to QUARANTINED safety floor
    record = temp_mcp_manager.install_candidate(candidate, quarantine=True)
    assert record.name == "spotify-player"
    assert record.status == OnboardingStatus.QUARANTINED

    # Verify persistent retrieval
    servers = temp_mcp_manager.list_installed_servers()
    assert len(servers) == 1
    assert servers[0].name == "spotify-player"
    assert servers[0].status == OnboardingStatus.QUARANTINED

    # 2. Advance to ACTIVE once reviewed/approved
    ok = temp_mcp_manager.set_server_status("spotify-player", OnboardingStatus.ACTIVE)
    assert ok is True

    servers = temp_mcp_manager.list_installed_servers()
    assert servers[0].status == OnboardingStatus.ACTIVE

    # 3. Disable server
    temp_mcp_manager.set_server_status("spotify-player", OnboardingStatus.DISABLED)
    servers = temp_mcp_manager.list_installed_servers()
    assert servers[0].status == OnboardingStatus.DISABLED
