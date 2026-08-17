"""Multi-Agent Swarm & Directed Acyclic Graph (DAG) Workflow Engine for Ren AI.

Orchestrates specialized subagents (Planner, Researcher, Coder, Verifier, Reporter)
executing concurrent and dependent multi-step workflows with topological scheduling
and real-time step streaming.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set

from src.logging import get_logger

logger = get_logger()


class AgentRole(str, Enum):
    PLANNER = "PLANNER"
    RESEARCHER = "RESEARCHER"
    CODER = "CODER"
    VERIFIER = "VERIFIER"
    REPORTER = "REPORTER"


class NodeStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


@dataclass
class SwarmNode:
    node_id: str
    role: AgentRole
    prompt: str
    action_fn: Callable[[Dict[str, Any]], Any]
    dependencies: List[str] = field(default_factory=list)
    status: NodeStatus = NodeStatus.PENDING
    result: Any = None
    error: Optional[str] = None
    started_at: Optional[float] = None
    completed_at: Optional[float] = None


class SwarmGraph:
    """DAG Workflow Scheduler for collaborative multi-agent execution."""

    def __init__(self, name: str = "SwarmWorkflow") -> None:
        self.name = name
        self.nodes: Dict[str, SwarmNode] = {}
        self._listeners: List[Callable[[SwarmNode, str], None]] = []

    def add_node(
        self,
        node_id: str,
        role: AgentRole | str,
        prompt: str,
        action_fn: Callable[[Dict[str, Any]], Any],
        dependencies: Optional[List[str]] = None,
    ) -> SwarmNode:
        agent_role = AgentRole(role) if isinstance(role, str) else role
        node = SwarmNode(
            node_id=node_id,
            role=agent_role,
            prompt=prompt,
            action_fn=action_fn,
            dependencies=dependencies or [],
        )
        self.nodes[node_id] = node
        return node

    def add_listener(self, listener: Callable[[SwarmNode, str], None]) -> None:
        self._listeners.append(listener)

    def _emit(self, node: SwarmNode, event_type: str) -> None:
        for listener in self._listeners:
            try:
                listener(node, event_type)
            except Exception as e:
                logger.debug("Swarm event listener error: %s", e)

    def _check_cycles(self) -> None:
        """Validates that the dependency graph has no cycles."""
        visited: Set[str] = set()
        rec_stack: Set[str] = set()

        def dfs(node_id: str):
            visited.add(node_id)
            rec_stack.add(node_id)

            node = self.nodes.get(node_id)
            if node:
                for dep_id in node.dependencies:
                    if dep_id not in visited:
                        if dfs(dep_id):
                            return True
                    elif dep_id in rec_stack:
                        return True

            rec_stack.remove(node_id)
            return False

        for n_id in self.nodes:
            if n_id not in visited:
                if dfs(n_id):
                    raise ValueError(f"Dependency cycle detected in SwarmGraph '{self.name}'")

    async def execute(self) -> Dict[str, Any]:
        """Executes nodes concurrently in topological order as dependencies complete."""
        self._check_cycles()
        completed_results: Dict[str, Any] = {}
        running_tasks: Dict[str, asyncio.Task] = {}
        pending_nodes = set(self.nodes.keys())

        logger.info("🐝 SwarmGraph '%s': Starting execution of %d nodes", self.name, len(self.nodes))

        while pending_nodes or running_tasks:
            # 1. Find nodes ready to run (all dependencies completed)
            ready_nodes = [
                n_id for n_id in pending_nodes
                if all(dep in completed_results for dep in self.nodes[n_id].dependencies)
            ]

            for n_id in ready_nodes:
                pending_nodes.remove(n_id)
                node = self.nodes[n_id]
                node.status = NodeStatus.RUNNING
                node.started_at = time.time()
                self._emit(node, "STARTED")

                # Prepare upstream context from completed dependencies
                upstream_ctx = {
                    dep: completed_results[dep]
                    for dep in node.dependencies
                    if dep in completed_results
                }

                # Spawn async task
                task = asyncio.create_task(
                    self._run_node_action(node, upstream_ctx),
                    name=f"swarm:{n_id}",
                )
                running_tasks[n_id] = task

            if not running_tasks:
                if pending_nodes:
                    raise RuntimeError(f"Deadlock detected in SwarmGraph: unresolvable dependencies for {pending_nodes}")
                break

            # 2. Wait for at least one running task to complete
            done, _ = await asyncio.wait(
                running_tasks.values(),
                return_when=asyncio.FIRST_COMPLETED,
            )

            # 3. Process completed tasks
            for n_id, task in list(running_tasks.items()):
                if task in done:
                    node = self.nodes[n_id]
                    del running_tasks[n_id]
                    try:
                        res = await task
                        node.result = res
                        node.status = NodeStatus.COMPLETED
                        node.completed_at = time.time()
                        completed_results[n_id] = res
                        self._emit(node, "COMPLETED")
                        logger.info("✅ SwarmNode '%s' (%s) completed", n_id, node.role.value)
                    except Exception as ex:
                        node.error = str(ex)
                        node.status = NodeStatus.FAILED
                        node.completed_at = time.time()
                        self._emit(node, "FAILED")
                        logger.error("❌ SwarmNode '%s' failed: %s", n_id, ex, exc_info=True)
                        raise

        return completed_results

    async def _run_node_action(self, node: SwarmNode, upstream_ctx: Dict[str, Any]) -> Any:
        res = node.action_fn(upstream_ctx)
        if asyncio.iscoroutine(res):
            return await res
        return res
