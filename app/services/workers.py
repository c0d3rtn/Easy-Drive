"""Run blocking callables off the GUI thread and deliver results back on it."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal, Slot

from app.utils.errors import CancelledError, DriveFlowError

logger = logging.getLogger(__name__)


class _Dispatcher(QObject):
    """Lives in the GUI thread; queued signal delivery guarantees callbacks run there."""

    call = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.call.connect(self._invoke, Qt.ConnectionType.QueuedConnection)

    @Slot(object)
    def _invoke(self, fn: Callable[[], None]) -> None:
        try:
            fn()
        except Exception:
            logger.exception("Error in worker callback")


_dispatcher: _Dispatcher | None = None
_pool: QThreadPool | None = None


def _ensure() -> tuple[_Dispatcher, QThreadPool]:
    global _dispatcher, _pool
    if _dispatcher is None:
        _dispatcher = _Dispatcher()
        _pool = QThreadPool()
        _pool.setMaxThreadCount(6)
    assert _pool is not None
    return _dispatcher, _pool


class _Task(QRunnable):
    def __init__(
        self,
        fn: Callable[[], Any],
        ok: Callable[[Any], None] | None,
        fail: Callable[[DriveFlowError], None] | None,
        cancel: threading.Event | None,
    ) -> None:
        super().__init__()
        self.fn, self.ok, self.fail, self.cancel = fn, ok, fail, cancel
        self.setAutoDelete(True)

    def run(self) -> None:
        disp, _ = _ensure()
        try:
            result = self.fn()
        except CancelledError:
            return
        except DriveFlowError as exc:
            err: DriveFlowError = exc
        except Exception as exc:
            logger.exception("Background task failed")
            err = DriveFlowError("Something went wrong.", detail=f"{type(exc).__name__}: {exc}")
        else:
            if self.ok is not None and not (self.cancel and self.cancel.is_set()):
                ok = self.ok
                disp.call.emit(lambda: ok(result))
            return
        if self.fail is not None and not (self.cancel and self.cancel.is_set()):
            fail = self.fail
            disp.call.emit(lambda: fail(err))


def run_async(
    fn: Callable[[], Any],
    on_result: Callable[[Any], None] | None = None,
    on_error: Callable[[DriveFlowError], None] | None = None,
    cancel: threading.Event | None = None,
) -> None:
    """Execute ``fn`` in the thread pool; callbacks run on the GUI thread."""
    _, pool = _ensure()
    pool.start(_Task(fn, on_result, on_error, cancel))
