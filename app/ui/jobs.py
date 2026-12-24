"""오래 걸리는 일을 화면과 따로 돌리기."""

from __future__ import annotations

import threading
from collections.abc import Callable

from PySide6.QtCore import QObject, Signal

from app.pipeline import Cancelled


class Job(QObject):
    """work(report, cancel)를 다른 스레드에서 돌리고 결과를 화면 스레드로 알립니다."""

    progress = Signal(str, float)  # 문구, 진행률(모르면 -1)
    done = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, work: Callable, parent: QObject | None = None):
        super().__init__(parent)
        self._work = work
        self._cancel = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def cancel(self) -> None:
        self._cancel.set()

    def wait(self, timeout: float) -> bool:
        self._thread.join(timeout)
        return not self._thread.is_alive()

    def _run(self) -> None:
        def report(message: str, fraction: float | None = None) -> None:
            self.progress.emit(message, -1.0 if fraction is None else fraction)

        try:
            result = self._work(report, self._cancel)
        except Cancelled:
            self.cancelled.emit()
        except Exception as e:  # 어떤 오류든 화면에 알려야 한다
            self.failed.emit(str(e) or type(e).__name__)
        else:
            self.done.emit(result)
