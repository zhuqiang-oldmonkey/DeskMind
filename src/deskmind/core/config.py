"""应用全局配置与 Windows 用户数据路径解析。"""

import os
from pathlib import Path

APP_NAME = "DeskMind"
APP_DISPLAY_NAME = "DeskMind · AI 桌面任务管家"
APP_VERSION = "0.1.0"


def get_app_data_dir() -> Path:
    """获取应用本地数据根目录，并确保 data 与 logs 子目录存在。

    优先级：
    1. 环境变量 DESKMIND_DATA_DIR（主要用于测试隔离）
    2. Windows 用户本地数据目录 %LOCALAPPDATA%\\DeskMind
    3. Windows 漫游数据目录 %APPDATA%\\DeskMind
    4. 用户主目录下 ~/.deskmind
    """
    override = os.environ.get("DESKMIND_DATA_DIR", "").strip()
    if override:
        base_dir = Path(override)
    else:
        local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app_data:
            base_dir = Path(local_app_data) / APP_NAME
        else:
            roaming_app_data = os.environ.get("APPDATA", "").strip()
            if roaming_app_data:
                base_dir = Path(roaming_app_data) / APP_NAME
            else:
                base_dir = Path.home() / ".deskmind"

    base_dir.mkdir(parents=True, exist_ok=True)
    (base_dir / "data").mkdir(parents=True, exist_ok=True)
    (base_dir / "logs").mkdir(parents=True, exist_ok=True)
    return base_dir


def get_database_path(data_dir: Path | None = None) -> Path:
    """返回本地 SQLite 数据库文件路径。"""
    root = data_dir if data_dir is not None else get_app_data_dir()
    db_dir = root / "data"
    db_dir.mkdir(parents=True, exist_ok=True)
    return db_dir / "deskmind.db"


def get_log_dir(data_dir: Path | None = None) -> Path:
    """返回日志文件存储目录。"""
    root = data_dir if data_dir is not None else get_app_data_dir()
    log_dir = root / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir
