"""One request at a time for work that holds several copies of a large file in memory."""

from collections.abc import Iterator
from contextlib import contextmanager
from threading import Lock

from fastapi import HTTPException

# Account export, restore preview and restore share ``app.state.restore_slot``: each holds
# several copies of a whole archive, so no two of them may overlap in one process.
BACKUP_BUSY_DETAIL = "另一個備份匯出或還原正在處理，請稍後再試。"


@contextmanager
def exclusive_slot(slot: Lock, busy_detail: str) -> Iterator[None]:
    """Hold ``slot`` (one per process, on ``app.state``) or answer 429 at once.

    A busy slot is rejected instead of queued, so waiting requests never pile up threads or
    memory, and nothing is parsed or stored (SPEC-074, SPEC-184).
    """
    if not slot.acquire(blocking=False):
        raise HTTPException(429, detail=busy_detail, headers={"Retry-After": "5"})
    try:
        yield
    finally:
        slot.release()
