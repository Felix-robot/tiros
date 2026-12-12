from app.agent.schemas import ToolCallDecision
from app.agent.tools import ToolError, ToolRegistry, ToolRisk


class AgentGuardrails:
    """Deterministic policy boundary around untrusted model decisions."""

    def validate_tool_decision(
        self,
        decision: ToolCallDecision,
        registry: ToolRegistry,
        *,
        allowed_tool_names: set[str] | None = None,
    ) -> None:
        tool = registry.get(decision.tool_name)
        if allowed_tool_names is not None and tool.name not in allowed_tool_names:
            raise ToolError(f"Tool unavailable in current interaction mode: {tool.name}")
        if tool.risk_level == ToolRisk.R3_PROHIBITED:
            raise ToolError(f"Prohibited tool: {tool.name}")
