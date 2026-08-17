"""Tests for Multi-Agent Swarm DAG Execution Engine."""

import asyncio
import pytest

from src.mcp.swarm.graph import SwarmGraph, AgentRole, NodeStatus


@pytest.mark.asyncio
async def test_swarm_dag_linear_and_parallel_execution():
    graph = SwarmGraph(name="AuditWorkflow")
    events = []

    graph.add_listener(lambda node, event: events.append((node.node_id, event)))

    # Step 1: Planner
    graph.add_node(
        node_id="plan",
        role=AgentRole.PLANNER,
        prompt="Break down audit steps",
        action_fn=lambda ctx: {"target_modules": ["auth", "payments"]},
    )

    # Step 2: Researcher (depends on plan)
    graph.add_node(
        node_id="research_auth",
        role=AgentRole.RESEARCHER,
        prompt="Research auth module",
        action_fn=lambda ctx: f"Auth researched based on {ctx['plan']['target_modules'][0]}",
        dependencies=["plan"],
    )

    # Step 3: Parallel Researcher (depends on plan)
    graph.add_node(
        node_id="research_payments",
        role=AgentRole.RESEARCHER,
        prompt="Research payments module",
        action_fn=lambda ctx: f"Payments researched based on {ctx['plan']['target_modules'][1]}",
        dependencies=["plan"],
    )

    # Step 4: Verifier (depends on both researchers)
    graph.add_node(
        node_id="verify",
        role=AgentRole.VERIFIER,
        prompt="Verify both research findings",
        action_fn=lambda ctx: f"Verified: [{ctx['research_auth']}] AND [{ctx['research_payments']}]",
        dependencies=["research_auth", "research_payments"],
    )

    results = await graph.execute()

    assert "plan" in results
    assert "research_auth" in results
    assert "research_payments" in results
    assert "verify" in results

    assert results["verify"] == "Verified: [Auth researched based on auth] AND [Payments researched based on payments]"
    assert graph.nodes["verify"].status == NodeStatus.COMPLETED


def test_swarm_cycle_detection():
    graph = SwarmGraph(name="CycleTest")
    graph.add_node("A", AgentRole.PLANNER, "Step A", lambda ctx: None, dependencies=["B"])
    graph.add_node("B", AgentRole.CODER, "Step B", lambda ctx: None, dependencies=["A"])

    with pytest.raises(ValueError, match="Dependency cycle detected"):
        asyncio.run(graph.execute())
