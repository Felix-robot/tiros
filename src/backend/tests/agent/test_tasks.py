import asyncio
import uuid
from typing import Any

import pytest
from fastapi import BackgroundTasks

from app import tasks
from app.core.config import settings


def test_retry_uses_new_arq_job_id(monkeypatch: pytest.MonkeyPatch) -> None:
    jobs: list[str] = []

    class Pool:
        async def enqueue_job(
            self, function: str, run_id: str, *, _job_id: str
        ) -> None:
            assert function == "process_agent_run_job"
            assert uuid.UUID(run_id)
            jobs.append(_job_id)

        async def aclose(self) -> None:
            return None

    async def pool_factory(*args: Any) -> Pool:
        del args
        return Pool()

    monkeypatch.setattr(settings, "TASK_QUEUE_MODE", "arq")
    monkeypatch.setattr(tasks, "create_pool", pool_factory)
    run_id = uuid.uuid4()
    for version in (5, 9):
        asyncio.run(tasks.dispatch_agent_run(
            run_id=run_id,
            background_tasks=BackgroundTasks(),
            inline_handler=lambda _run_id: None,
            job_id=f"{run_id}:retry:{version}",
        ))
    assert jobs == [f"{run_id}:retry:5", f"{run_id}:retry:9"]
