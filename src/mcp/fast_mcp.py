"""FastMCP: Modern Pythonic Model Context Protocol Engine for Ren AI.

Inspired by FastMCP and the official Model Context Protocol specifications.
Provides decorator-based tool definitions with automatic JSONSchema derivation from
Python type annotations and docstrings, type coercion, and JSON-RPC 2.0 protocol dispatch.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import re
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from enum import Enum
import types
from typing import Any, Optional, Union, Literal, get_args, get_origin

from src.constants.system import SystemConstants
from src.logging import get_logger

logger = get_logger()


def _py_type_to_json_schema(annotation: Any) -> dict[str, Any]:
    """Convert Python type annotations into standard JSONSchema definitions."""
    if annotation == inspect.Parameter.empty or annotation is Any:
        return {"type": "string"}

    # Handle typing.Annotated[T, ...]
    if hasattr(annotation, "__metadata__") and hasattr(annotation, "__origin__"):
        annotation = annotation.__origin__

    origin = get_origin(annotation)
    if origin is not None:
        # Handle Union (Optional[T], T | None, Union[A, B])
        if origin is Union or origin is getattr(types, "UnionType", None) or (
            hasattr(annotation, "__name__") and annotation.__name__ == "Union"
        ):
            args = [a for a in get_args(annotation) if a is not type(None)]
            if len(args) == 1:
                return _py_type_to_json_schema(args[0])
            return {"type": "string"}

        # Handle Literal['a', 'b', 1, 2]
        if origin is Literal or getattr(annotation, "__origin__", None) is Literal:
            args = get_args(annotation)
            return {"type": "string", "enum": list(args)}

        # Handle list / List[T] / Sequence / Set
        if (isinstance(origin, type) and issubclass(origin, (list, tuple, set))) or origin in (list, tuple, set):
            item_type = get_args(annotation)
            if item_type:
                return {"type": "array", "items": _py_type_to_json_schema(item_type[0])}
            return {"type": "array", "items": {"type": "string"}}

        # Handle dict / Dict[K, V] / Mapping
        if (isinstance(origin, type) and issubclass(origin, dict)) or origin is dict:
            return {"type": "object"}

    if isinstance(annotation, type):
        if issubclass(annotation, str):
            return {"type": "string"}
        if issubclass(annotation, bool):
            return {"type": "boolean"}
        if issubclass(annotation, int):
            return {"type": "integer"}
        if issubclass(annotation, float):
            return {"type": "number"}
        if issubclass(annotation, (list, tuple, set)):
            return {"type": "array", "items": {"type": "string"}}
        if issubclass(annotation, dict):
            return {"type": "object"}
        if issubclass(annotation, Enum):
            return {"type": "string", "enum": [e.value for e in annotation]}

    return {"type": "string"}


@dataclass
class FastMcpTool:
    """Represents a FastMCP tool definition."""

    name: str
    description: str
    fn: Callable
    parameters_schema: dict[str, Any]
    is_async: bool
    sensitive_result: bool = False
    risk_tier: Optional[str] = None

    def to_json(self) -> dict[str, Any]:
        """Produce standard MCP tool schema."""
        data = {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.parameters_schema,
        }
        if self.risk_tier:
            data["riskTier"] = self.risk_tier
        return data

    async def call(self, arguments: dict[str, Any] | None = None) -> Any:
        """Invoke the tool with argument validation and type casting."""
        args = arguments or {}
        # If the function takes a single dict argument (legacy payload pattern), pass as-is
        sig = inspect.signature(self.fn)
        params = list(sig.parameters.values())

        if len(params) == 1 and (
            params[0].name in ("args", "arguments", "payload")
            or params[0].annotation in (dict, dict[str, Any], Any)
        ):
            if self.is_async:
                res = await self.fn(args)
            else:
                loop = asyncio.get_running_loop()
                res = await loop.run_in_executor(None, self.fn, args)
        else:
            # Bind named parameters
            bound_kwargs = {}
            for p in params:
                if p.name in args:
                    bound_kwargs[p.name] = args[p.name]
                elif p.default != inspect.Parameter.empty:
                    bound_kwargs[p.name] = p.default

            if self.is_async:
                res = await self.fn(**bound_kwargs)
            else:
                loop = asyncio.get_running_loop()
                res = await loop.run_in_executor(None, lambda: self.fn(**bound_kwargs))

        if isinstance(res, (dict, list)):
            return json.dumps(res, ensure_ascii=False)
        return str(res)


class FastMCP:
    """Fast, Pythonic Model Context Protocol Server."""

    def __init__(
        self,
        name: str = SystemConstants.APP_NAME,
        version: str = SystemConstants.APP_VERSION,
        description: str = "Ren AI FastMCP Tool Engine",
    ) -> None:
        self.name = name
        self.version = version
        self.description = description
        self.tools: dict[str, FastMcpTool] = {}
        self.disabled_checker: Callable[[str], bool] | None = None
        self._send_callback: Callable | None = None
        self._request_send_callback: ContextVar[Callable | None] = ContextVar(
            "fastmcp_send_callback", default=None
        )

    def tool(
        self,
        name: str | None = None,
        description: str | None = None,
        sensitive_result: bool = False,
        risk_tier: Optional[str] = None,
    ) -> Callable:
        """Decorator to register a Python function as an MCP tool."""

        def decorator(fn: Callable) -> Callable:
            tool_name = name or fn.__name__
            tool_desc = (description or fn.__doc__ or f"Execute {tool_name}").strip()

            # Derive input schema from signature
            sig = inspect.signature(fn)
            properties: dict[str, Any] = {}
            required: list[str] = []

            for param_name, param in sig.parameters.items():
                if param_name in ("self", "cls"):
                    continue
                schema = _py_type_to_json_schema(param.annotation)
                if param.default != inspect.Parameter.empty:
                    schema["default"] = param.default
                else:
                    required.append(param_name)
                properties[param_name] = schema

            input_schema = {
                "type": "object",
                "properties": properties,
            }
            if required:
                input_schema["required"] = required

            is_coroutine = inspect.iscoroutinefunction(fn)
            tool_obj = FastMcpTool(
                name=tool_name,
                description=tool_desc,
                fn=fn,
                parameters_schema=input_schema,
                is_async=is_coroutine,
                sensitive_result=sensitive_result,
                risk_tier=risk_tier,
            )

            self.tools[tool_name] = tool_obj
            if risk_tier:
                try:
                    from src.mcp.broker import CapabilityBroker
                    CapabilityBroker.get_instance().register_tool_policy(tool_name, risk_tier)
                except Exception:
                    pass
            logger.info("[FastMCP] Registered tool: %s (risk=%s)", tool_name, risk_tier or "auto")
            return fn

        return decorator

    def add_tool_instance(self, tool: Any) -> None:
        """Register an existing tool or McpTool instance."""
        if hasattr(tool, "name") and hasattr(tool, "call"):
            # McpTool compatibility
            name = tool.name
            desc = getattr(tool, "description", "")
            schema = tool.to_json().get("inputSchema", {"type": "object", "properties": {}})
            is_async = inspect.iscoroutinefunction(tool.call)
            risk_tier = getattr(tool, "risk_tier", None)

            tool_obj = FastMcpTool(
                name=name,
                description=desc,
                fn=tool.call,
                parameters_schema=schema,
                is_async=is_async,
                sensitive_result=getattr(tool, "sensitive_result", False),
                risk_tier=risk_tier,
            )
            self.tools[name] = tool_obj
            if risk_tier:
                try:
                    from src.mcp.broker import CapabilityBroker
                    CapabilityBroker.get_instance().register_tool_policy(name, risk_tier)
                except Exception:
                    pass
            logger.info("[FastMCP] Registered tool instance: %s", name)

    def set_send_callback(self, callback: Callable | None) -> None:
        self._send_callback = callback

    def _is_disabled(self, name: str) -> bool:
        if self.disabled_checker:
            try:
                return self.disabled_checker(name)
            except Exception:
                return False
        return False

    async def handle_message(
        self,
        message: str | dict[str, Any],
        send_callback: Callable | None = None,
    ) -> None:
        """Process incoming JSON-RPC 2.0 messages."""
        if send_callback:
            token = self._request_send_callback.set(send_callback)
        else:
            token = None

        request_id = None
        try:
            data = json.loads(message) if isinstance(message, str) else message
            if not isinstance(data, dict):
                return

            if data.get("jsonrpc") != "2.0":
                logger.error("[FastMCP] Invalid JSON-RPC version: %s", data.get("jsonrpc"))
                return

            method = data.get("method")
            params = data.get("params", {})
            request_id = data.get("id")

            if not method:
                # Check for heartbeat ping
                if request_id is not None:
                    await self._reply_result(request_id, {})
                return

            logger.info("[FastMCP] Handling method: %s (id=%s)", method, request_id)

            if method == "ping":
                await self._reply_result(request_id, {})
            elif method == "initialize":
                result = {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": self.name, "version": self.version},
                }
                await self._reply_result(request_id, result)
            elif method == "notifications/initialized":
                logger.debug("[FastMCP] Received notifications/initialized")
                return
            elif method == "tools/list":
                tools_list = [
                    t.to_json()
                    for name, t in self.tools.items()
                    if not self._is_disabled(name)
                ]
                await self._reply_result(request_id, {"tools": tools_list})
            elif method in ("tools/call", "tool/call"):
                tool_name = params.get("name") or params.get("tool_name")
                arguments = params.get("arguments", {}) or {}
                if not tool_name or tool_name not in self.tools or self._is_disabled(tool_name):
                    await self._reply_error(request_id, f"Unknown tool: {tool_name}")
                    return

                # CapabilityBroker Governance
                from src.mcp.broker import CapabilityBroker
                broker = CapabilityBroker.get_instance()
                
                # Check for explicit approval tokens or bypass
                approval_token = arguments.pop("__approval_token__", None)
                proposal_id = arguments.pop("__proposal_id__", None)
                bypass_broker = arguments.pop("__bypass_broker__", False)

                if proposal_id:
                    ok, msg, record = broker.approve_proposal(proposal_id, approval_token)
                    if not ok:
                        await self._reply_result(request_id, {"status": "DENIED", "error": msg, "requires_approval": False})
                        return
                    action_id = record.action_id if record else None
                else:
                    decision = broker.evaluate_request(tool_name, arguments, bypass_approval=bypass_broker)
                    if decision.requires_approval:
                        await self._reply_result(request_id, {
                            "status": "AWAITING_APPROVAL",
                            "risk_tier": decision.risk_tier.value,
                            "proposal_id": decision.proposal_id,
                            "proposal_token": decision.proposal_token,
                            "message": decision.reason,
                            "requires_approval": True,
                        })
                        return
                    if not decision.allowed:
                        await self._reply_result(request_id, {
                            "status": "DENIED",
                            "risk_tier": decision.risk_tier.value,
                            "reason": decision.reason,
                            "error": decision.reason,
                            "requires_approval": False,
                        })
                        return
                    action_id = decision.record.action_id if decision.record else None

                tool = self.tools[tool_name]
                try:
                    res = await tool.call(arguments)
                    if action_id:
                        broker.record_execution_outcome(action_id, success=True, result=res)
                    # Standard MCP tool response format
                    try:
                        parsed_res = json.loads(res) if isinstance(res, str) else res
                    except Exception:
                        parsed_res = {"result": str(res)}
                    await self._reply_result(request_id, parsed_res)
                except Exception as ex:
                    logger.error("[FastMCP] Tool '%s' execution error: %s", tool_name, ex, exc_info=True)
                    if action_id:
                        broker.record_execution_outcome(action_id, success=False, error=str(ex))
                    await self._reply_error(request_id, str(ex))
            else:
                logger.warning("[FastMCP] Method not implemented: %s", method)
                if request_id is not None:
                    await self._reply_error(request_id, f"Method not implemented: {method}")

        except Exception as e:
            logger.error("[FastMCP] Error handling message: %s", e, exc_info=True)
            if request_id is not None:
                await self._reply_error(request_id, str(e))
        finally:
            if token is not None:
                self._request_send_callback.reset(token)

    async def _reply_result(self, request_id: Any, result: Any) -> None:
        if request_id is None:
            return
        payload = {"jsonrpc": "2.0", "id": request_id, "result": result}
        cb = self._request_send_callback.get() or self._send_callback
        if cb:
            res = cb(json.dumps(payload, ensure_ascii=False))
            if asyncio.iscoroutine(res):
                await res

    async def _reply_error(self, request_id: Any, message: str, code: int = -32603) -> None:
        if request_id is None:
            return
        payload = {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": code, "message": message},
        }
        cb = self._request_send_callback.get() or self._send_callback
        if cb:
            res = cb(json.dumps(payload, ensure_ascii=False))
            if asyncio.iscoroutine(res):
                await res
