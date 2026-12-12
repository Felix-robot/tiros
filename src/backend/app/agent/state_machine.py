from enum import StrEnum


class RunStatus(StrEnum):
    RECEIVED = "RECEIVED"
    CONTEXT_BUILDING = "CONTEXT_BUILDING"
    PLANNING = "PLANNING"
    TOOL_VALIDATING = "TOOL_VALIDATING"
    TOOL_EXECUTING = "TOOL_EXECUTING"
    OBSERVING = "OBSERVING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    RESPONDING = "RESPONDING"
    COMPLETED = "COMPLETED"
    FAILED_RETRYABLE = "FAILED_RETRYABLE"
    FAILED_FINAL = "FAILED_FINAL"
    CANCELLED = "CANCELLED"


TERMINAL_STATUSES = {
    RunStatus.COMPLETED,
    RunStatus.FAILED_FINAL,
    RunStatus.CANCELLED,
}


ALLOWED_TRANSITIONS: dict[RunStatus, set[RunStatus]] = {
    RunStatus.RECEIVED: {RunStatus.CONTEXT_BUILDING, RunStatus.CANCELLED},
    RunStatus.CONTEXT_BUILDING: {
        RunStatus.PLANNING,
        RunStatus.FAILED_RETRYABLE,
        RunStatus.FAILED_FINAL,
        RunStatus.CANCELLED,
    },
    RunStatus.PLANNING: {
        RunStatus.TOOL_VALIDATING,
        RunStatus.RESPONDING,
        RunStatus.FAILED_RETRYABLE,
        RunStatus.FAILED_FINAL,
        RunStatus.CANCELLED,
    },
    RunStatus.TOOL_VALIDATING: {
        RunStatus.TOOL_EXECUTING,
        RunStatus.AWAITING_APPROVAL,
        RunStatus.PLANNING,
        RunStatus.FAILED_FINAL,
        RunStatus.CANCELLED,
    },
    RunStatus.TOOL_EXECUTING: {
        RunStatus.OBSERVING,
        RunStatus.FAILED_RETRYABLE,
        RunStatus.FAILED_FINAL,
        RunStatus.CANCELLED,
    },
    RunStatus.OBSERVING: {
        RunStatus.PLANNING,
        RunStatus.RESPONDING,
        RunStatus.FAILED_FINAL,
        RunStatus.CANCELLED,
    },
    RunStatus.AWAITING_APPROVAL: {
        RunStatus.TOOL_EXECUTING,
        RunStatus.PLANNING,
        RunStatus.CANCELLED,
        RunStatus.FAILED_FINAL,
    },
    RunStatus.RESPONDING: {
        RunStatus.COMPLETED,
        RunStatus.FAILED_RETRYABLE,
        RunStatus.FAILED_FINAL,
        RunStatus.CANCELLED,
    },
    RunStatus.FAILED_RETRYABLE: {
        RunStatus.CONTEXT_BUILDING,
        RunStatus.CANCELLED,
        RunStatus.FAILED_FINAL,
    },
    RunStatus.COMPLETED: set(),
    RunStatus.FAILED_FINAL: set(),
    RunStatus.CANCELLED: set(),
}


class InvalidRunTransition(ValueError):
    pass


def ensure_transition(current: str, target: RunStatus) -> None:
    current_status = RunStatus(current)
    if target not in ALLOWED_TRANSITIONS[current_status]:
        raise InvalidRunTransition(f"Cannot transition {current_status} to {target}")
