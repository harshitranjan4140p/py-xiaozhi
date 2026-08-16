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

    def add_front_conductor_tools(self):
        """Register direct FastMCP tools for Level 1 Front Voice AI (Single Ultra-Aware Brain)."""
        original_tools = self.tools.copy()
        self.tools.clear()

        from src.mcp.tools.agent_routing import register_agent_routing_tools
        from src.mcp.tools.capabilities import register_capability_tools
        from src.mcp.tools.context import register_context_tools
        from src.mcp.tools.mem0_memory import register_mem0_tools
        from src.mcp.tools.scheduler import register_scheduler_tools
        from src.mcp.tools.time_tools import register_time_tools
        from src.mcp.tools.whatsapp_mudslide import register_whatsapp_mudslide_tools

        register_agent_routing_tools(self.add_tool)
        register_context_tools(self.add_tool)
        register_capability_tools(self.add_tool)
        register_mem0_tools(self.add_tool)
        register_time_tools(self.add_tool, self._timer_service)
        register_scheduler_tools(self.add_tool)
        register_whatsapp_mudslide_tools(self.add_tool)
        self.tools.extend(original_tools)

    def add_common_tools(self, music_player=None, volume_controller=None):
        """Register all common tool packages."""
        original_tools = self.tools.copy()
        self.tools.clear()

        from src.mcp.tools.agent_routing import register_agent_routing_tools
        from src.mcp.tools.app import register_app_tools
        from src.mcp.tools.browser_access import register_browser_tools
        from src.mcp.tools.browser_use import register_browser_use_tools
        from src.mcp.tools.calendar import register_calendar_tools
        from src.mcp.tools.capabilities import register_capability_tools
        from src.mcp.tools.codex_cli import register_codex_tools
        from src.mcp.tools.context import register_context_tools
        from src.mcp.tools.external_mcp_bridge import register_external_mcp_tools
        from src.mcp.tools.financial_advisor import register_financial_advisor_tools
        from src.mcp.tools.gmail import register_gmail_tools
        from src.mcp.tools.lightrag import register_lightrag_tools
        from src.mcp.tools.mem0_memory import register_mem0_tools
        from src.mcp.tools.memory import register_memory_tools
        from src.mcp.tools.omniparser import register_omniparser_tools
        from src.mcp.tools.pc_access import register_pc_tools
        from src.mcp.tools.public_apis import register_public_api_tools
        from src.mcp.tools.qol_tools import register_qol_tools
        from src.mcp.tools.scheduler import register_scheduler_tools
        from src.mcp.tools.security_audit import register_security_audit_tools
        from src.mcp.tools.time_tools import register_time_tools
        from src.mcp.tools.volume import register_volume_tools
        from src.mcp.tools.weather import register_weather_tools
        from src.mcp.tools.web_access import register_web_tools
        from src.mcp.tools.whatsapp_mudslide import register_whatsapp_mudslide_tools
        from src.mcp.tools.windows_computer_use import register_computer_use_tools
        from src.mcp.tools.windows_control import register_windows_tools

        register_capability_tools(self.add_tool)
        register_context_tools(self.add_tool)
        register_time_tools(self.add_tool, self._timer_service)
        register_scheduler_tools(self.add_tool)
        register_agent_routing_tools(self.add_tool)
        register_memory_tools(self.add_tool)
        register_mem0_tools(self.add_tool)
        register_web_tools(self.add_tool)
        register_browser_tools(self.add_tool)
        register_browser_use_tools(self.add_tool)
        register_whatsapp_mudslide_tools(self.add_tool)
        register_windows_tools(self.add_tool)
        register_computer_use_tools(self.add_tool)
        register_omniparser_tools(self.add_tool)
        register_lightrag_tools(self.add_tool)
        register_external_mcp_tools(self.add_tool)
        register_public_api_tools(self.add_tool)
        register_security_audit_tools(self.add_tool)
        register_financial_advisor_tools(self.add_tool)
        register_qol_tools(self.add_tool)
        register_gmail_tools(self.add_tool)
        register_weather_tools(self.add_tool)
        register_pc_tools(self.add_tool)
        register_volume_tools(self.add_tool, volume_controller)
        register_app_tools(self.add_tool)
        register_calendar_tools(self.add_tool)
        register_codex_tools(self.add_tool)

        # External plugins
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
