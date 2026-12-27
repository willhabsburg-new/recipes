"""Keeps one person from hogging a small server. In memory: the app is a single process."""

import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, status

_lock = threading.Lock()
_hits: dict[tuple[str, int], deque[float]] = defaultdict(deque)


def limit(what: str, user_id: int, most: int, per_seconds: int = 3600) -> None:
    now = time.monotonic()
    with _lock:
        hits = _hits[(what, user_id)]
        while hits and hits[0] <= now - per_seconds:
            hits.popleft()
        if len(hits) >= most:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                                f"That's a lot of {what} in a short time. Try again later.")
        hits.append(now)


def reset() -> None:
    with _lock:
        _hits.clear()
