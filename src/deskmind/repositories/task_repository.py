"""任务与动态记录的 SQLite 仓储实现。"""

import sqlite3
from datetime import datetime

from deskmind.database.connection import DatabaseManager
from deskmind.models.task import (
    DashboardStats,
    Task,
    TaskActivity,
    TaskCreate,
    TaskFilter,
    TaskPriority,
    TaskStatus,
    TaskUpdate,
)
from deskmind.utils.datetime_utils import is_overdue, is_today, now_dt, now_str


class TaskRepository:
    """负责 tasks 与 task_activities 表的增删改查。"""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @staticmethod
    def _row_to_task(row: sqlite3.Row) -> Task:
        return Task(
            id=int(row["id"]),
            title=str(row["title"]),
            description=str(row["description"] or ""),
            source_app=str(row["source_app"] or "manual"),
            assigner=str(row["assigner"] or ""),
            due_at=row["due_at"],
            priority=TaskPriority(row["priority"]),
            status=TaskStatus(row["status"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    @staticmethod
    def _row_to_activity(row: sqlite3.Row) -> TaskActivity:
        return TaskActivity(
            id=int(row["id"]),
            task_id=int(row["task_id"]) if row["task_id"] is not None else None,
            task_title=str(row["task_title"]),
            action=str(row["action"]),
            detail=str(row["detail"] or ""),
            created_at=str(row["created_at"]),
        )

    def create(self, data: TaskCreate, timestamp: str | None = None) -> Task:
        """创建任务并返回完整实体。"""
        ts = timestamp or now_str()
        with self.db.session() as conn:
            cur = conn.execute(
                """
                INSERT INTO tasks (
                    title, description, source_app, assigner,
                    due_at, priority, status, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data.title,
                    data.description,
                    data.source_app or "manual",
                    data.assigner,
                    data.due_at,
                    data.priority.value,
                    data.status.value,
                    ts,
                    ts,
                ),
            )
            task_id = int(cur.lastrowid)
            row = conn.execute(
                "SELECT * FROM tasks WHERE id = ?", (task_id,)
            ).fetchone()
            assert row is not None
            return self._row_to_task(row)

    def get_by_id(self, task_id: int) -> Task | None:
        """按 ID 查询单个任务。"""
        with self.db.session() as conn:
            row = conn.execute(
                "SELECT * FROM tasks WHERE id = ?", (task_id,)
            ).fetchone()
            return self._row_to_task(row) if row is not None else None

    def list_tasks(self, task_filter: TaskFilter | None = None) -> list[Task]:
        """按状态、优先级与关键字筛选任务列表。"""
        conditions: list[str] = []
        params: list[object] = []

        if task_filter is not None:
            if task_filter.status is not None:
                conditions.append("status = ?")
                params.append(task_filter.status.value)
            if task_filter.priority is not None:
                conditions.append("priority = ?")
                params.append(task_filter.priority.value)
            if task_filter.keyword:
                like = f"%{task_filter.keyword}%"
                conditions.append(
                    "(title LIKE ? OR description LIKE ? OR assigner LIKE ?)"
                )
                params.extend([like, like, like])

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        sql = f"""
            SELECT * FROM tasks
            {where_clause}
            ORDER BY
                CASE status
                    WHEN 'in_progress' THEN 0
                    WHEN 'pending' THEN 1
                    WHEN 'completed' THEN 2
                    WHEN 'cancelled' THEN 3
                    ELSE 4
                END ASC,
                CASE priority
                    WHEN 'urgent' THEN 0
                    WHEN 'high' THEN 1
                    WHEN 'normal' THEN 2
                    WHEN 'low' THEN 3
                    ELSE 4
                END ASC,
                id DESC
        """
        with self.db.session() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [self._row_to_task(row) for row in rows]

    def list_recent(self, limit: int = 8) -> list[Task]:
        """查询最近创建的任务。"""
        with self.db.session() as conn:
            rows = conn.execute(
                "SELECT * FROM tasks ORDER BY created_at DESC, id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [self._row_to_task(row) for row in rows]

    def update(
        self, task_id: int, data: TaskUpdate, timestamp: str | None = None
    ) -> Task | None:
        """更新指定任务，未找到时返回 None。"""
        existing = self.get_by_id(task_id)
        if existing is None:
            return None

        ts = timestamp or now_str()
        title = data.title if data.title is not None else existing.title
        description = (
            data.description if data.description is not None else existing.description
        )
        source_app = (
            data.source_app if data.source_app is not None else existing.source_app
        )
        assigner = data.assigner if data.assigner is not None else existing.assigner
        if data.clear_due_at:
            due_at = None
        elif data.due_at is not None:
            due_at = data.due_at
        else:
            due_at = existing.due_at
        priority = data.priority if data.priority is not None else existing.priority
        status = data.status if data.status is not None else existing.status

        with self.db.session() as conn:
            conn.execute(
                """
                UPDATE tasks
                SET title = ?, description = ?, source_app = ?, assigner = ?,
                    due_at = ?, priority = ?, status = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    title,
                    description,
                    source_app,
                    assigner,
                    due_at,
                    priority.value,
                    status.value,
                    ts,
                    task_id,
                ),
            )
            row = conn.execute(
                "SELECT * FROM tasks WHERE id = ?", (task_id,)
            ).fetchone()
            return self._row_to_task(row) if row is not None else None

    def delete(self, task_id: int) -> bool:
        """删除任务，返回是否实际删除了记录。"""
        with self.db.session() as conn:
            cur = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            return cur.rowcount > 0

    def count_dashboard_stats(
        self, reference_dt: datetime | None = None
    ) -> DashboardStats:
        """统计首页仪表盘所需的四项核心指标。"""
        ref = reference_dt or now_dt()
        with self.db.session() as conn:
            rows = conn.execute(
                "SELECT status, due_at, created_at FROM tasks"
            ).fetchall()

        today_count = 0
        pending_count = 0
        completed_count = 0
        overdue_count = 0

        for row in rows:
            status = TaskStatus(row["status"])
            due_at = row["due_at"]
            created_at = row["created_at"]

            if is_today(created_at, reference=ref) or is_today(due_at, reference=ref):
                today_count += 1
            if status in (TaskStatus.PENDING, TaskStatus.IN_PROGRESS):
                pending_count += 1
            elif status == TaskStatus.COMPLETED:
                completed_count += 1

            is_open = status in (TaskStatus.PENDING, TaskStatus.IN_PROGRESS)
            if is_overdue(due_at, is_open=is_open, reference=ref):
                overdue_count += 1

        return DashboardStats(
            today_count=today_count,
            pending_count=pending_count,
            completed_count=completed_count,
            overdue_count=overdue_count,
        )

    def add_activity(
        self,
        task_id: int | None,
        task_title: str,
        action: str,
        detail: str = "",
        timestamp: str | None = None,
    ) -> TaskActivity:
        """写入一条任务动态记录。"""
        ts = timestamp or now_str()
        with self.db.session() as conn:
            cur = conn.execute(
                """
                INSERT INTO task_activities (task_id, task_title, action, detail, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (task_id, task_title, action, detail, ts),
            )
            activity_id = int(cur.lastrowid)
            row = conn.execute(
                "SELECT * FROM task_activities WHERE id = ?", (activity_id,)
            ).fetchone()
            assert row is not None
            return self._row_to_activity(row)

    def list_recent_activities(self, limit: int = 12) -> list[TaskActivity]:
        """获取最近任务动态列表。"""
        with self.db.session() as conn:
            rows = conn.execute(
                "SELECT * FROM task_activities ORDER BY created_at DESC, id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [self._row_to_activity(row) for row in rows]
