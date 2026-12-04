"""桌面悬浮便签的 SQLite 仓储实现。"""

import sqlite3

from deskmind.database.connection import DatabaseManager
from deskmind.models.note import StickyNote, StickyNoteCreate, StickyNoteUpdate
from deskmind.utils.datetime_utils import now_str


class NoteRepository:
    """负责 sticky_notes 表的增删改查。"""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @staticmethod
    def _row_to_note(row: sqlite3.Row) -> StickyNote:
        return StickyNote(
            id=int(row["id"]),
            task_id=int(row["task_id"]),
            pos_x=int(row["pos_x"]),
            pos_y=int(row["pos_y"]),
            width=int(row["width"]),
            is_collapsed=bool(row["is_collapsed"]),
            is_visible=bool(row["is_visible"]),
            always_on_top=bool(row["always_on_top"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def create(
        self, data: StickyNoteCreate, timestamp: str | None = None
    ) -> StickyNote:
        """创建便签记录。"""
        ts = timestamp or now_str()
        with self.db.session() as conn:
            cur = conn.execute(
                """
                INSERT INTO sticky_notes (
                    task_id, pos_x, pos_y, width,
                    is_collapsed, is_visible, always_on_top,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data.task_id,
                    data.pos_x,
                    data.pos_y,
                    data.width,
                    int(data.is_collapsed),
                    int(data.is_visible),
                    int(data.always_on_top),
                    ts,
                    ts,
                ),
            )
            note_id = int(cur.lastrowid)
            row = conn.execute(
                "SELECT * FROM sticky_notes WHERE id = ?", (note_id,)
            ).fetchone()
            assert row is not None
            return self._row_to_note(row)

    def get_by_id(self, note_id: int) -> StickyNote | None:
        """按便签 ID 查询。"""
        with self.db.session() as conn:
            row = conn.execute(
                "SELECT * FROM sticky_notes WHERE id = ?", (note_id,)
            ).fetchone()
            return self._row_to_note(row) if row is not None else None

    def get_by_task_id(self, task_id: int) -> StickyNote | None:
        """按关联任务 ID 查询。"""
        with self.db.session() as conn:
            row = conn.execute(
                "SELECT * FROM sticky_notes WHERE task_id = ?", (task_id,)
            ).fetchone()
            return self._row_to_note(row) if row is not None else None

    def list_all(self) -> list[StickyNote]:
        """列出全部便签。"""
        with self.db.session() as conn:
            rows = conn.execute(
                "SELECT * FROM sticky_notes ORDER BY updated_at DESC, id DESC"
            ).fetchall()
            return [self._row_to_note(row) for row in rows]

    def list_visible(self) -> list[StickyNote]:
        """列出当前处于可见状态的便签。"""
        with self.db.session() as conn:
            rows = conn.execute(
                "SELECT * FROM sticky_notes WHERE is_visible = 1 ORDER BY id ASC"
            ).fetchall()
            return [self._row_to_note(row) for row in rows]

    def update(
        self, note_id: int, data: StickyNoteUpdate, timestamp: str | None = None
    ) -> StickyNote | None:
        """更新指定便签的属性。"""
        existing = self.get_by_id(note_id)
        if existing is None:
            return None

        ts = timestamp or now_str()
        pos_x = data.pos_x if data.pos_x is not None else existing.pos_x
        pos_y = data.pos_y if data.pos_y is not None else existing.pos_y
        width = data.width if data.width is not None else existing.width
        is_collapsed = (
            data.is_collapsed
            if data.is_collapsed is not None
            else existing.is_collapsed
        )
        is_visible = (
            data.is_visible if data.is_visible is not None else existing.is_visible
        )
        always_on_top = (
            data.always_on_top
            if data.always_on_top is not None
            else existing.always_on_top
        )

        with self.db.session() as conn:
            conn.execute(
                """
                UPDATE sticky_notes
                SET pos_x = ?, pos_y = ?, width = ?,
                    is_collapsed = ?, is_visible = ?, always_on_top = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    pos_x,
                    pos_y,
                    width,
                    int(is_collapsed),
                    int(is_visible),
                    int(always_on_top),
                    ts,
                    note_id,
                ),
            )
            row = conn.execute(
                "SELECT * FROM sticky_notes WHERE id = ?", (note_id,)
            ).fetchone()
            return self._row_to_note(row) if row is not None else None

    def set_all_visibility(self, visible: bool, timestamp: str | None = None) -> int:
        """批量设置所有便签的显示状态，返回受影响行数。"""
        ts = timestamp or now_str()
        with self.db.session() as conn:
            cur = conn.execute(
                "UPDATE sticky_notes SET is_visible = ?, updated_at = ?",
                (int(visible), ts),
            )
            return int(cur.rowcount)

    def delete(self, note_id: int) -> bool:
        """删除便签记录（不影响对应任务）。"""
        with self.db.session() as conn:
            cur = conn.execute("DELETE FROM sticky_notes WHERE id = ?", (note_id,))
            return cur.rowcount > 0
