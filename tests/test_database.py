"""数据库初始化、约束与持久化单元测试。"""

import sqlite3
from pathlib import Path

from deskmind.core.config import get_app_data_dir, get_database_path
from deskmind.database.connection import DatabaseManager


def test_app_data_dir_respects_localappdata_when_no_override(
    tmp_path: Path, monkeypatch
) -> None:
    """未设置 DESKMIND_DATA_DIR 时应放到 Windows LOCALAPPDATA\\DeskMind。"""
    monkeypatch.delenv("DESKMIND_DATA_DIR", raising=False)
    fake_local = tmp_path / "LocalAppData"
    monkeypatch.setenv("LOCALAPPDATA", str(fake_local))

    data_dir = get_app_data_dir()
    db_file = get_database_path()

    assert data_dir == fake_local / "DeskMind"
    assert db_file == fake_local / "DeskMind" / "data" / "deskmind.db"
    assert (data_dir / "data").is_dir()
    assert (data_dir / "logs").is_dir()


def test_database_auto_initializes_tables(tmp_path: Path) -> None:
    """DatabaseManager.initialize() 应自动创建库文件与全部核心表。"""
    db_file = tmp_path / "nested" / "deskmind.db"
    manager = DatabaseManager(db_file)
    manager.initialize()

    assert db_file.exists()

    with manager.session() as conn:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        table_names = {row["name"] for row in rows}
        fk_enabled = conn.execute("PRAGMA foreign_keys;").fetchone()[0]

    assert {"tasks", "sticky_notes", "task_activities", "app_settings"}.issubset(
        table_names
    )
    assert fk_enabled == 1


def test_database_persists_across_reopen_and_enforces_cascade(tmp_path: Path) -> None:
    """重新实例化 DatabaseManager 后数据不丢失，且删除任务级联清理便签。"""
    db_file = tmp_path / "persist.db"
    first_mgr = DatabaseManager(db_file)
    first_mgr.initialize()

    with first_mgr.session() as conn:
        cur = conn.execute(
            """
            INSERT INTO tasks (title, description, priority, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            ("持久化测试", "验证重启保留", "high", "pending", "2026-12-04 10:00:00", "2026-12-04 10:00:00"),
        )
        task_id = cur.lastrowid
        conn.execute(
            """
            INSERT INTO sticky_notes (task_id, pos_x, pos_y, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (task_id, 220, 180, "2026-12-04 10:00:00", "2026-12-04 10:00:00"),
        )

    # 模拟程序重启后重新连接
    second_mgr = DatabaseManager(db_file)
    second_mgr.initialize()
    with second_mgr.session() as conn:
        task_row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        note_row = conn.execute(
            "SELECT * FROM sticky_notes WHERE task_id = ?", (task_id,)
        ).fetchone()
        assert task_row is not None
        assert task_row["title"] == "持久化测试"
        assert note_row is not None
        assert note_row["pos_x"] == 220

        # 删除任务后外键级联删除便签
        conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        remaining_note = conn.execute(
            "SELECT * FROM sticky_notes WHERE task_id = ?", (task_id,)
        ).fetchone()
        assert remaining_note is None


def test_database_session_rolls_back_on_error(tmp_path: Path) -> None:
    """事务内异常时应自动回滚，不写入脏数据。"""
    db_file = tmp_path / "rollback.db"
    manager = DatabaseManager(db_file)
    manager.initialize()

    try:
        with manager.session() as conn:
            conn.execute(
                """
                INSERT INTO tasks (title, created_at, updated_at)
                VALUES (?, ?, ?)
                """,
                ("未提交任务", "2026-12-04 10:00:00", "2026-12-04 10:00:00"),
            )
            raise sqlite3.OperationalError("模拟写入中断")
    except sqlite3.OperationalError:
        pass

    with manager.session() as conn:
        count = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        assert count == 0
