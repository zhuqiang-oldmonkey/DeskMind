"""基于 Loguru 的日志初始化配置。"""

import sys
from pathlib import Path

from loguru import logger

_CONFIGURED_LOG_FILE: Path | None = None


def setup_logger(log_dir: Path) -> Path:
    """配置控制台与本地文件日志，避免重复注册 handler。"""
    global _CONFIGURED_LOG_FILE

    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "deskmind.log"

    if _CONFIGURED_LOG_FILE == log_file:
        return log_file

    logger.remove()

    if sys.stderr is not None:
        logger.add(
            sys.stderr,
            level="INFO",
            format=(
                "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
                "<level>{level: <7}</level> | "
                "<cyan>{name}</cyan>:<cyan>{function}</cyan> - "
                "<level>{message}</level>"
            ),
        )

    logger.add(
        log_file,
        level="DEBUG",
        rotation="5 MB",
        retention="14 days",
        encoding="utf-8",
        enqueue=True,
        format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level: <7} | {name}:{function}:{line} - {message}",
    )

    _CONFIGURED_LOG_FILE = log_file
    logger.info(f"日志系统初始化完成: {log_file}")
    return log_file
