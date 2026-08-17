"""MCP Server Implementation for Python powered by FastMCP.

Reference: https://modelcontextprotocol.io/specification/2024-11-05
Combines high-level Pythonic FastMCP tool registration with container lifecycle management.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from contextvars import ContextVar
from typing import Any

from src.constants.system import SystemConstants
from src.logging import get_logger
from src.mcp.fast_mcp import FastMCP
from src.mcp.tooling import McpTool, PropertyList

logger = get_logger()


class McpServer:
    """MCP Server Implementation powered by FastMCP.

    Created by ServiceContainer and injected through McpPlugin / LocalMcpHub.
    """

    def __init__(self):
        from src.mcp.tools.time_tools import TimerService

        self.fast_mcp = FastMCP(
            name=SystemConstants.APP_NAME,
            version=SystemConstants.APP_VERSION,
        )
        self.fast_mcp.disabled_checker = lambda name: name in self._disabled_tool_names()
        self.tools: list[McpTool] = []
        self._send_callback: Callable | None = None
        self._request_send_callback: ContextVar[Callable | None] = ContextVar(
            "mcp_request_send_callback", default=None
        )
        self._camera = None
        self._timer_service = TimerService()
        self._plugin_tool_owner: dict[str, str] = {}

    def _disabled_tool_names(self) -> set[str]:
        """Read MCP_TOOLS.DISABLED from config."""
        try:
            from src.mcp.tool_catalog import normalize_disabled
            from src.utils.config_manager import get_config

            raw = get_config().get_config("MCP_TOOLS.DISABLED", []) or []
            return set(normalize_disabled(raw))
        except Exception:
            return set()

    def _iter_enabled_tools(self):
        disabled = self._disabled_tool_names()
        for tool in self.tools:
            if tool.name not in disabled:
                yield tool

    def tool(
        self,
        name: str | None = None,
        description: str | None = None,
        sensitive_result: bool = False,
    ) -> Callable:
        """Pythonic decorator to register a function as an MCP tool."""
        return self.fast_mcp.tool(
            name=name, description=description, sensitive_result=sensitive_result
        )

    def set_send_callback(self, callback: Callable | None):
        """Set message sending callback; pass None to unbind."""
        self._send_callback = callback
        self.fast_mcp.set_send_callback(callback)

    def set_camera(self, camera) -> None:
        """Inject camera instance for vision tools."""
        self._camera = camera
        if camera is not None:
            try:
                from src.mcp.tools.camera.register import register_camera_tools
                register_camera_tools(self.add_tool, camera)
            except Exception as e:
                logger.warning(f"Failed to register camera tools: {e}", exc_info=True)

    def get_camera(self):
        return self._camera

    def detach(self) -> None:
        """Detach runtime dependencies on shutdown."""
        self._send_callback = None
        self._camera = None
        self._timer_service.shutdown()
        self.fast_mcp.set_send_callback(None)

    def add_tool(self, tool: McpTool | tuple[str, str, PropertyList, Callable]):
        """Register a tool instance."""
        if isinstance(tool, tuple):
            name, description, properties, callback = tool
            tool = McpTool(name, description, properties, callback)

        # Prevent duplicate registration
        if any(t.name == tool.name for t in self.tools):
            logger.warning(f"Tool {tool.name} already added (refusing duplicate)")
            return

        logger.info(f"[McpServer] Add tool: {tool.name}")
        self.tools.append(tool)
        self.fast_mcp.add_tool_instance(tool)

    def remove_tools_by_names(self, names: set[str] | list[str]) -> int:
        """Remove tools by name."""
        name_set = set(names)
        if not name_set:
            return 0
        before = len(self.tools)
        self.tools = [t for t in self.tools if t.name not in name_set]
        for name in name_set:
            self.fast_mcp.tools.pop(name, None)
        return before - len(self.tools)

    def unload_plugin(self, plugin_id: str) -> int:
        """Unload external plugin tools."""
        from src.mcp.plugins.registry import PluginRegistry

        reg = PluginRegistry(tool_owner=self._plugin_tool_owner)
        return reg.unload_plugin(self, plugin_id)

    def reload_external_plugins(
        self, music_player=None, volume_controller=None
    ) -> list:
        """Reload external plugins from config."""
        if self._plugin_tool_owner:
            names = set(self._plugin_tool_owner.keys())
            self.remove_tools_by_names(names)
            self._plugin_tool_owner.clear()

        from src.mcp.plugins.loader import load_mcp_plugins_from_config

        capabilities = {}
        if music_player is not None:
            capabilities["music_player"] = music_player
        try:
            from src.utils.config_manager import get_config

            capabilities["config_readonly"] = get_config()
        except Exception:
            pass

        return load_mcp_plugins_from_config(
            self.add_tool,
            capabilities=capabilities,
            tool_owner=self._plugin_tool_owner,
        )

    def add_front_conductor_tools(self, music_player=None, volume_controller=None):
        """Register direct FastMCP tools for Level 1 Front Voice AI (Single Ultra-Aware Brain)."""
        self.add_common_tools(music_player=music_player, volume_controller=volume_controller)

    def add_common_tools(self, music_player=None, volume_controller=None):
        """Register all common tool packages safely with graceful fallback for optional dependencies."""
        original_tools = self.tools.copy()
        self.tools.clear()

        def _safe_reg(name: str, loader_fn):
            try:
                loader_fn()
            except Exception as e:
                logger.debug("Tool package '%s' skipped (optional dependency not installed): %s", name, e)

        _safe_reg("capabilities", lambda: __import__("src.mcp.tools.capabilities", fromlist=["register_capability_tools"]).register_capability_tools(self.add_tool))
        _safe_reg("context", lambda: __import__("src.mcp.tools.context", fromlist=["register_context_tools"]).register_context_tools(self.add_tool))
        _safe_reg("background_worker", lambda: __import__("src.mcp.tools.background_worker", fromlist=["register_background_worker_tools"]).register_background_worker_tools(self.add_tool))
        _safe_reg("time_tools", lambda: __import__("src.mcp.tools.time_tools", fromlist=["register_time_tools"]).register_time_tools(self.add_tool, self._timer_service))
        _safe_reg("scheduler", lambda: __import__("src.mcp.tools.scheduler", fromlist=["register_scheduler_tools"]).register_scheduler_tools(self.add_tool))
        _safe_reg("memory", lambda: __import__("src.mcp.tools.memory", fromlist=["register_memory_tools"]).register_memory_tools(self.add_tool))
        _safe_reg("mem0", lambda: __import__("src.mcp.tools.mem0_memory", fromlist=["register_mem0_tools"]).register_mem0_tools(self.add_tool))
        _safe_reg("web", lambda: __import__("src.mcp.tools.web_access", fromlist=["register_web_tools"]).register_web_tools(self.add_tool))
        _safe_reg("browser", lambda: __import__("src.mcp.tools.browser_access", fromlist=["register_browser_tools"]).register_browser_tools(self.add_tool))
        _safe_reg("browser_use", lambda: __import__("src.mcp.tools.browser_use", fromlist=["register_browser_use_tools"]).register_browser_use_tools(self.add_tool))
        _safe_reg("whatsapp", lambda: __import__("src.mcp.tools.whatsapp_mudslide", fromlist=["register_whatsapp_mudslide_tools"]).register_whatsapp_mudslide_tools(self.add_tool))
        _safe_reg("screenshot", lambda: __import__("src.mcp.tools.screenshot", fromlist=["register_screenshot_tools"]).register_screenshot_tools(self.add_tool))
        _safe_reg("windows", lambda: __import__("src.mcp.tools.windows_control", fromlist=["register_windows_tools"]).register_windows_tools(self.add_tool))
        _safe_reg("computer_use", lambda: __import__("src.mcp.tools.windows_computer_use", fromlist=["register_computer_use_tools"]).register_computer_use_tools(self.add_tool))
        _safe_reg("omniparser", lambda: __import__("src.mcp.tools.omniparser", fromlist=["register_omniparser_tools"]).register_omniparser_tools(self.add_tool))
        _safe_reg("lightrag", lambda: __import__("src.mcp.tools.lightrag", fromlist=["register_lightrag_tools"]).register_lightrag_tools(self.add_tool))
        _safe_reg("calendar", lambda: __import__("src.mcp.tools.calendar", fromlist=["register_calendar_tools"]).register_calendar_tools(self.add_tool))
        _safe_reg("external_mcp", lambda: __import__("src.mcp.tools.external_mcp_bridge", fromlist=["register_external_mcp_tools"]).register_external_mcp_tools(self.add_tool))
        _safe_reg("public_apis", lambda: __import__("src.mcp.tools.public_apis", fromlist=["register_public_api_tools"]).register_public_api_tools(self.add_tool))
        _safe_reg("security_audit", lambda: __import__("src.mcp.tools.security_audit", fromlist=["register_security_audit_tools"]).register_security_audit_tools(self.add_tool))
        _safe_reg("financial_advisor", lambda: __import__("src.mcp.tools.financial_advisor", fromlist=["register_financial_advisor_tools"]).register_financial_advisor_tools(self.add_tool))
        _safe_reg("qol_tools", lambda: __import__("src.mcp.tools.qol_tools", fromlist=["register_qol_tools"]).register_qol_tools(self.add_tool))
        _safe_reg("gmail", lambda: __import__("src.mcp.tools.gmail", fromlist=["register_gmail_tools"]).register_gmail_tools(self.add_tool))
        _safe_reg("weather", lambda: __import__("src.mcp.tools.weather", fromlist=["register_weather_tools"]).register_weather_tools(self.add_tool))
        _safe_reg("pc_access", lambda: __import__("src.mcp.tools.pc_access", fromlist=["register_pc_tools"]).register_pc_tools(self.add_tool))
        _safe_reg("volume", lambda: __import__("src.mcp.tools.volume", fromlist=["register_volume_tools"]).register_volume_tools(self.add_tool, volume_controller))
        _safe_reg("music", lambda: __import__("src.mcp.tools.music", fromlist=["register_music_tools"]).register_music_tools(self.add_tool, music_player))
        _safe_reg("app", lambda: __import__("src.mcp.tools.app", fromlist=["register_app_tools"]).register_app_tools(self.add_tool))
        _safe_reg("codex", lambda: __import__("src.mcp.tools.codex_cli", fromlist=["register_codex_tools"]).register_codex_tools(self.add_tool))

        logger.info(
            "Common tools registration completed. Total active tools: %d",
            len(self.tools),
        )# External plugins
        try:
            from src.mcp.plugins.loader import load_mcp_plugins_from_config

            capabilities = {}
            if music_player is not None:
                capabilities["music_player"] = music_player
            try:
                from src.utils.config_manager import get_config

                capabilities["config_readonly"] = get_config()
            except Exception:
                pass

            load_mcp_plugins_from_config(
                self.add_tool,
                capabilities=capabilities,
                tool_owner=self._plugin_tool_owner,
            )
        except Exception as e:
            logger.error(f"Failed to load external MCP plugins: {e}", exc_info=True)

        self.tools.extend(original_tools)

    async def parse_message(
        self,
        message: str | dict[str, Any],
        send_callback: Callable | None = None,
    ):
        """Parse and process incoming MCP message using FastMCP."""
        await self.fast_mcp.handle_message(message, send_callback=send_callback)

    async def handle_message(
        self,
        message: str | dict[str, Any],
        send_callback: Callable | None = None,
    ):
        """Handle incoming MCP message (alias for parse_message)."""
        await self.parse_message(message, send_callback=send_callback)
