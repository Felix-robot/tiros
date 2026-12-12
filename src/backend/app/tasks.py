import uuid

from arq import create_pool
from arq.connections import RedisSettings
from fastapi import BackgroundTasks

from app.core.config import settings


async def dispatch_agent_run(
    *, run_id: uuid.UUID, background_tasks: BackgroundTasks, inline_handler: object,
    job_id: str | None = None,
) -> None:
    """Queue in production; preserve zero-infrastructure local/test execution."""
    if settings.TASK_QUEUE_MODE == "inline":
        background_tasks.add_task(inline_handler, run_id)  # type: ignore[arg-type]
        return
    pool = await create_pool(RedisSettings.from_dsn(settings.REDIS_URL))
    try:
        await pool.enqueue_job("process_agent_run_job", str(run_id), _job_id=job_id or str(run_id))
    finally:
        await pool.aclose()
