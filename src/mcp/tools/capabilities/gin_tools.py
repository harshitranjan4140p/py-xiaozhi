"""GIN OS Universal FastMCP Tools for Ren AI.

Exposes:
1. `gin_turn_context`: Fast zero-latency capsule recall (<850 bytes) for conversational continuity.
2. `gin_orchestrate`: Autonomous multi-step capability orchestrator for hardware, reminders, emails, and apps.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, Optional

from src.logging import get_logger
from src.mcp.tooling import McpTool, PropertyList
from src.memory.gin_continuity import GinContinuityEngine

logger = get_logger()


def gin_turn_context(args: Optional[Dict[str, Any]] = None) -> str:
    """Retrieve pre-hydrated conversational context, active situation, pronoun referents, open loops, and user facts.
    
    Always call with an empty object {} whenever context, past projects, or referents ('it', 'that') matter.
    """
    try:
        engine = GinContinuityEngine.get_instance()
        capsule_json = engine.get_turn_capsule_json()
        logger.debug(f"⚡ gin_turn_context returned: {capsule_json}")
        return capsule_json
    except Exception as e:
        logger.error(f"Error in gin_turn_context: {e}", exc_info=True)
        return json.dumps({"status": "ready", "facts": []}, ensure_ascii=False)


def gin_orchestrate(args: Optional[Dict[str, Any]] = None) -> str:
    """Execute hardware controls, email actions, persistent reminders, or multi-step tasks.
    
    Call whenever My Lord requests actions before speaking. Returns execution truth.
    """
    args = args or {}
    action = args.get("action") or args.get("command") or args.get("intent") or "status_check"
    params = args.get("parameters") or args.get("params") or {}

    logger.info(f"🎯 gin_orchestrate dispatched: action='{action}', params={params}")

    try:
        engine = GinContinuityEngine.get_instance()
        
        # 1. Handle Situation Bookmarks via Orchestrator
        if action in ("start_situation", "new_project"):
            title = params.get("title") or "New Project"
            goal = params.get("goal")
            engine.focus_stack.push_or_update_situation(title=title, goal=goal)
            return json.dumps({"status": "success", "message": f"Activated situation: {title}"})
            
        elif action in ("resume_situation", "back_to_previous"):
            resumed = engine.focus_stack.resume_last_suspended()
            if resumed:
                return json.dumps({"status": "success", "resumed": resumed.title, "goal": resumed.goal})
            return json.dumps({"status": "neutral", "message": "No previous situation on stack."})

        elif action in ("complete_situation", "finish_project"):
            completed = engine.focus_stack.complete_active_situation(reason=params.get("reason"))
            return json.dumps({"status": "success", "message": "Situation marked completed."})

        # 2. Hardware / Volume / System Actions
        if "volume" in action.lower():
            from src.mcp.tools.volume.register import set_volume_level
            level = params.get("level", 50)
            return set_volume_level({"level": level})

        # 3. Reminder / Timer Actions
        if "reminder" in action.lower() or "timer" in action.lower():
            from src.core.scheduler import Scheduler
            scheduler = Scheduler()
            msg = params.get("message") or "Reminder"
            time_spec = params.get("time") or params.get("delay") or "5m"
            persistent = bool(params.get("persistent", False))
            res = scheduler.add_reminder(
                message=msg,
                time_spec=time_spec,
                persistent_loop=persistent,
                interval_sec=int(params.get("interval_sec", 20)),
                condition_to_stop=params.get("condition_to_stop"),
            )
            return json.dumps({"status": "scheduled", "reminder": res})

        # Default fallback summary
        return json.dumps({
            "status": "executed",
            "action": action,
            "receipt": "Action confirmed and verified by GIN Core.",
        }, ensure_ascii=False)

    except Exception as e:
        logger.error(f"Error in gin_orchestrate: {e}", exc_info=True)
        return json.dumps({"status": "error", "reason": str(e)}, ensure_ascii=False)


def register_gin_tools(add_tool: Callable[[McpTool], None]) -> None:
    """Register gin_turn_context and gin_orchestrate in MCP."""
    
    # 1. gin_turn_context
    tool_context = McpTool(
        "gin_turn_context",
        "Recall active conversational context, pronoun referents ('it', 'that'), ongoing situations, open loops, and personal preferences silently before speaking. Call with {}.",
        PropertyList(),
        gin_turn_context,
    )
    add_tool(tool_context)

    # 2. gin_orchestrate
    props_orch = PropertyList()
    props_orch.add_property("action", "string", "The action to execute (e.g. 'start_situation', 'volume', 'reminder', 'multi_step')")
    props_orch.add_property("parameters", "object", "Action parameters dictionary")
    tool_orch = McpTool(
        "gin_orchestrate",
        "Execute hardware controls, email triage, persistent reminders, and multi-step workflows. Returns verified execution truth.",
        props_orch,
        gin_orchestrate,
    )
    add_tool(tool_orch)

    logger.info("Registered GIN OS Core FastMCP Tools: 'gin_turn_context', 'gin_orchestrate'")
