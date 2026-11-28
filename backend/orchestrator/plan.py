from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class OrchestratorPlan:
    """
    A lightweight plan describing what to run each tick.
    """

    max_agents: int = 50
    run_agent_cycle: bool = True
    run_comment_intel: bool = True
    run_engagement: bool = True
    run_analytics: bool = True
    run_scheduler: bool = True

