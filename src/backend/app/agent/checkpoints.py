from typing import Any, Protocol

from sqlmodel import Session

from app.agent.models import AgentRun


class CheckpointStore(Protocol):
    def load(self, run: AgentRun) -> dict[str, Any]: ...

    def save(self, run: AgentRun, value: dict[str, Any]) -> None: ...


class SqlCheckpointStore:
    """Durable checkpoint adapter backed by the AgentRun transaction."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def load(self, run: AgentRun) -> dict[str, Any]:
        return dict(run.checkpoint)

    def save(self, run: AgentRun, value: dict[str, Any]) -> None:
        run.checkpoint = value
        self.session.add(run)
