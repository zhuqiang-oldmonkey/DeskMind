"""DeskMind 程序主入口。"""

import argparse
import sys

from loguru import logger
from PySide6.QtCore import QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

from deskmind.bootstrap import DeskMindApp
from deskmind.ui.theme import LIGHT_STYLESHEET


def _install_excepthook() -> None:
    """捕获未处理异常并写入 Loguru 日志。"""
    def _handle_exception(exc_type, exc_value, exc_traceback) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_traceback)
            return
        logger.opt(exception=(exc_type, exc_value, exc_traceback)).critical(
            "发生未捕获异常"
        )

    sys.excepthook = _handle_exception


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """解析命令行参数。"""
    parser = argparse.ArgumentParser(description="DeskMind - AI 桌面任务管家")
    parser.add_argument(
        "--smoke-test-ms",
        type=int,
        default=0,
        help="仅用于自动化启动验证：在运行指定毫秒后自动退出。",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """创建 Qt 应用并启动 DeskMind。"""
    args = parse_args(argv)

    qt_app = QApplication(sys.argv if argv is None else ["deskmind", *argv])
    qt_app.setApplicationName("DeskMind")
    qt_app.setApplicationDisplayName("DeskMind - AI 桌面任务管家")
    # 关闭主窗口默认最小化到托盘，禁止在最后一个窗口关闭时直接终止进程
    qt_app.setQuitOnLastWindowClosed(False)
    qt_app.setFont(QFont("Microsoft YaHei UI", 10))
    qt_app.setStyleSheet(LIGHT_STYLESHEET)

    _install_excepthook()

    deskmind_app = DeskMindApp(qt_app)
    deskmind_app.start()

    if args.smoke_test_ms > 0:
        QTimer.singleShot(args.smoke_test_ms, deskmind_app.shutdown)

    return qt_app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
