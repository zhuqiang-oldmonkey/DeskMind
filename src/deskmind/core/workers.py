"""基于 QThreadPool 的后台线程工具，防止耗时操作阻塞 UI 主线程。"""

from collections.abc import Callable
from typing import Any

from loguru import logger
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal


class WorkerSignals(QObject):
    """后台任务完成与异常信号。"""

    finished = Signal(object)
    error = Signal(str)


class FunctionWorker(QRunnable):
    """封装任意可调用对象的线程池工作单元。"""

    def __init__(self, fn: Callable[[], Any]) -> None:
        super().__init__()
        self.fn = fn
        self.signals = WorkerSignals()

    def run(self) -> None:
        """在工作线程中执行目标函数并通过信号返回结果。"""
        try:
            result = self.fn()
        except Exception as exc:  # noqa: BLE001
            logger.exception("后台任务执行异常")
            self.signals.error.emit(str(exc))
            return
        self.signals.finished.emit(result)


def run_in_background(
    fn: Callable[[], Any],
    on_success: Callable[[Any], None] | None = None,
    on_error: Callable[[str], None] | None = None,
    owner: QObject | None = None,
) -> FunctionWorker:
    """提交任务到全局线程池，并安全地将结果回调到主线程。"""
    worker = FunctionWorker(fn)

    if on_success is not None:
        if owner is not None:
            def _safe_success(payload: Any) -> None:
                on_success(payload)

            worker.signals.finished.connect(_safe_success)
            # 当 owner 销毁时断开连接，避免向已销毁控件发回调
            owner.destroyed.connect(
                lambda *_args: _disconnect_signal(worker.signals.finished, _safe_success)
            )
        else:
            worker.signals.finished.connect(on_success)

    if on_error is not None:
        if owner is not None:
            def _safe_error(message: str) -> None:
                on_error(message)

            worker.signals.error.connect(_safe_error)
            owner.destroyed.connect(
                lambda *_args: _disconnect_signal(worker.signals.error, _safe_error)
            )
        else:
            worker.signals.error.connect(on_error)

    QThreadPool.globalInstance().start(worker)
    return worker


def _disconnect_signal(signal: Any, slot: Callable[..., Any]) -> None:
    """安全断开信号与槽的连接。"""
    try:
        signal.disconnect(slot)
    except (RuntimeError, TypeError):
        pass
