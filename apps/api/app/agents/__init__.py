"""Agent swarm. Importing this package registers all built-in tools and agents."""

import app.tools  # noqa: F401  (tools must be registered before agents use them)
from app.agents import sales, system  # noqa: F401
from app.agents.base import Agent, AgentContext, AgentResult, agent_registry, register_agent

__all__ = ["Agent", "AgentContext", "AgentResult", "agent_registry", "register_agent"]
