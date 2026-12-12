"""Server-sent event streams that hold no pooled database connection and no
worker thread while they wait (安全审查 2026-12-11 第 3 条).

The route checks access with its request session, closes that session, takes
one of the user's stream slots (SSE_MAX_STREAMS_PER_USER, else 429) and
returns ``event_stream_response``. Each poll opens its own short session in
the thread pool; between polls the stream sleeps on the event loop. The slot
is given back however the response ends (finished, idle limit, client gone).
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any

from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool
from starlette.types import Receive, Scope, Send

from app.core.ratelimit import stream_slots, too_many_streams

POLL_SECONDS = 0.25
HEARTBEAT_CYCLES = 60  # one comment line every 15 s keeps proxies from closing


@dataclass
class Frame:
    id: int
    event: str
    data: Any


@dataclass
class Batch:
    frames: list[Frame] = field(default_factory=list)
    done: bool = False


class _SlotStreamingResponse(StreamingResponse):
    def __init__(
        self,
        content: AsyncIterator[str],
        *,
        release: Callable[[], None],
        headers: dict[str, str],
    ) -> None:
        super().__init__(content, media_type="text/event-stream", headers=headers)
        self._release = release

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._release()


def idle_cycles(seconds: float) -> int:
    return max(1, int(seconds / POLL_SECONDS))


async def _frames(
    poll: Callable[[int], Batch],
    *,
    cursor: int,
    max_idle_cycles: int,
    on_heartbeat: Callable[[], None],
) -> AsyncIterator[str]:
    # A first chunk right away: GZipMiddleware holds the response headers
    # until the first body chunk, so without it a quiet stream would look
    # unanswered until the first event or heartbeat.
    yield ": open\n\n"
    idle = 0
    cycles = 0
    while True:
        cycles += 1
        if cycles % HEARTBEAT_CYCLES == 0:
            # Busy streams keep their slot alive too, not only idle ones.
            on_heartbeat()
        batch = await run_in_threadpool(poll, cursor)
        for frame in batch.frames:
            cursor = frame.id
            yield (
                f"id: {frame.id}\n"
                f"event: {frame.event}\n"
                f"data: {json.dumps(frame.data, ensure_ascii=False)}\n\n"
            )
        if batch.done:
            return
        if batch.frames:
            idle = 0
        else:
            idle += 1
            if idle >= max_idle_cycles:
                return
            if idle % HEARTBEAT_CYCLES == 0:
                yield ": heartbeat\n\n"
        await asyncio.sleep(POLL_SECONDS)


def event_stream_response(
    *,
    user_id: uuid.UUID,
    poll: Callable[[int], Batch],
    cursor: int,
    max_idle_cycles: int,
) -> StreamingResponse:
    """Take a stream slot for ``user_id`` (429 when all are in use) and stream
    ``poll(cursor)`` batches. ``poll`` runs in the thread pool and must open
    its own session."""

    slots = stream_slots()
    store = slots.acquire(user_id)
    if store is None:
        raise too_many_streams()
    released = False

    def release() -> None:
        nonlocal released
        if not released:
            released = True
            slots.release(user_id, store)

    return _SlotStreamingResponse(
        _frames(
            poll,
            cursor=cursor,
            max_idle_cycles=max_idle_cycles,
            on_heartbeat=lambda: slots.refresh(user_id, store),
        ),
        release=release,
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
