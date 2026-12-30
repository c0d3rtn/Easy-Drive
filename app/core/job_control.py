"""Cooperative cancel/pause control and progress accounting shared by all engines."""

from __future__ import annotations

import threading
import time
from collections import deque

from app.utils.errors import CancelledError, PausedError


class JobControl:
    """Thread-safe cancel/pause flags checked between chunks."""

    def __init__(self) -> None:
        self._cancel = threading.Event()
        self._pause = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def pause(self) -> None:
        self._pause.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    @property
    def paused(self) -> bool:
        return self._pause.is_set()

    @property
    def stopped(self) -> bool:
        return self._cancel.is_set() or self._pause.is_set()

    def check(self) -> None:
        if self._cancel.is_set():
            raise CancelledError("Cancelled")
        if self._pause.is_set():
            raise PausedError("Paused")

    def wait(self, seconds: float) -> None:
        """Sleep that wakes early when cancelled/paused, then raises accordingly."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.check()
            time.sleep(min(0.1, max(0.0, deadline - time.monotonic())))
        self.check()


class Limiter:
    """Resizable counting semaphore limiting concurrent file transfers."""

    def __init__(self, size: int) -> None:
        self._size = max(1, size)
        self._used = 0
        self._cond = threading.Condition()

    @property
    def size(self) -> int:
        return self._size

    def resize(self, size: int) -> None:
        with self._cond:
            self._size = max(1, size)
            self._cond.notify_all()

    def acquire(self, control: JobControl | None = None) -> None:
        with self._cond:
            while self._used >= self._size:
                if control is not None and control.stopped:
                    control.check()
                self._cond.wait(0.2)
            self._used += 1

    def release(self) -> None:
        with self._cond:
            self._used = max(0, self._used - 1)
            self._cond.notify()


class ProgressTracker:
    """Aggregates bytes across concurrent items and computes a smoothed speed."""

    def __init__(self, base_bytes: int = 0, window: float = 4.0) -> None:
        self._lock = threading.Lock()
        self._base = base_bytes
        self._inflight: dict[int, int] = {}
        self._samples: deque[tuple[float, int]] = deque()
        self._window = window

    def set_item(self, item_id: int, nbytes: int) -> None:
        with self._lock:
            self._inflight[item_id] = nbytes
            self._sample()

    def finish_item(self, item_id: int, nbytes: int) -> None:
        with self._lock:
            self._inflight.pop(item_id, None)
            self._base += nbytes
            self._sample()

    def drop_item(self, item_id: int) -> None:
        with self._lock:
            self._inflight.pop(item_id, None)

    def _sample(self) -> None:
        now = time.monotonic()
        self._samples.append((now, self._base + sum(self._inflight.values())))
        while self._samples and now - self._samples[0][0] > self._window:
            self._samples.popleft()

    @property
    def done_bytes(self) -> int:
        with self._lock:
            return self._base + sum(self._inflight.values())

    @property
    def speed(self) -> float:
        with self._lock:
            if len(self._samples) < 2:
                return 0.0
            t0, b0 = self._samples[0]
            t1, b1 = self._samples[-1]
            if time.monotonic() - t1 > self._window:
                return 0.0
            return max(0.0, (b1 - b0) / (t1 - t0)) if t1 > t0 else 0.0
