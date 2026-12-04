"""核心基础设施模块：配置、日志、事件总线、后台任务调度。"""

from deskmind.core.config import (
    APP_DISPLAY_NAME,
    APP_NAME,
    APP_VERSION,
    get_app_data_dir,
    get_database_path,
    get_log_dir,
)
from deskmind.core.events import AppEventBus
from deskmind.core.logger import setup_logger
from deskmind.core.workers import FunctionWorker, WorkerSignals, run_in_background

__all__ = [
    "APP_DISPLAY_NAME",
    "APP_NAME",
    "APP_VERSION",
    "AppEventBus",
    "FunctionWorker",
    "WorkerSignals",
    "get_app_data_dir",
    "get_database_path",
    "get_log_dir",
    "run_in_background",
    "setup_logger",
]
