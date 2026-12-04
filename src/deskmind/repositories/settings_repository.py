"""应用设置的 SQLite 键值仓储实现。"""

from deskmind.database.connection import DatabaseManager
from deskmind.utils.datetime_utils import now_str


class SettingsRepository:
    """负责 app_settings 键值表的读写。"""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def get_all(self) -> dict[str, str]:
        """读取全部配置键值对。"""
        with self.db.session() as conn:
            rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
            return {str(row["key"]): str(row["value"]) for row in rows}

    def set_many(
        self, items: dict[str, str], timestamp: str | None = None
    ) -> None:
        """批量写入或更新配置键值对。"""
        if not items:
            return
        ts = timestamp or now_str()
        with self.db.session() as conn:
            conn.executemany(
                """
                INSERT INTO app_settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                [(key, value, ts) for key, value in items.items()],
            )
