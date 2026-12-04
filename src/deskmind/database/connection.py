"""SQLite 数据库连接与初始化管理。"""

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from loguru import logger

from deskmind.database.schema import SCHEMA_SQL


class DatabaseManager:
    """负责 SQLite 数据库初始化、连接生命周期与线程安全访问。"""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self._lock = threading.RLock()
        self._initialized = False

    def initialize(self) -> None:
        """自动创建数据库文件与所需数据表。"""
        with self._lock:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self.db_path, timeout=30.0)
            try:
                conn.execute("PRAGMA journal_mode = WAL;")
                conn.execute("PRAGMA foreign_keys = ON;")
                conn.executescript(SCHEMA_SQL)
                conn.commit()
                self._initialized = True
                logger.info(f"SQLite 数据库初始化成功: {self.db_path}")
            except sqlite3.Error:
                conn.rollback()
                logger.exception("SQLite 数据库初始化失败")
                raise
            finally:
                conn.close()

    @contextmanager
    def session(self) -> Iterator[sqlite3.Connection]:
        """提供带事务管理的数据库连接上下文。"""
        with self._lock:
            if not self._initialized:
                self.initialize()
            conn = sqlite3.connect(self.db_path, timeout=30.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON;")
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
