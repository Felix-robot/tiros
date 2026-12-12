import pytest

from app.agent.state_machine import InvalidRunTransition, RunStatus, ensure_transition
from app.agent.tools import ToolError, ToolRegistry, ToolRisk


def test_run_state_machine_accepts_expected_path() -> None:
    ensure_transition(RunStatus.RECEIVED, RunStatus.CONTEXT_BUILDING)
    ensure_transition(RunStatus.CONTEXT_BUILDING, RunStatus.PLANNING)
    ensure_transition(RunStatus.PLANNING, RunStatus.TOOL_VALIDATING)
    ensure_transition(RunStatus.TOOL_VALIDATING, RunStatus.AWAITING_APPROVAL)
    ensure_transition(RunStatus.AWAITING_APPROVAL, RunStatus.TOOL_EXECUTING)


def test_terminal_run_cannot_resume() -> None:
    with pytest.raises(InvalidRunTransition):
        ensure_transition(RunStatus.COMPLETED, RunStatus.PLANNING)


def test_tool_registry_is_closed_and_publish_requires_approval() -> None:
    registry = ToolRegistry()
    assert registry.get("publish_request").risk_level == ToolRisk.R2_SIDE_EFFECT
    assert registry.get("create_request_draft").risk_level == ToolRisk.R1_DRAFT
    with pytest.raises(ToolError):
        registry.get("execute_sql")
