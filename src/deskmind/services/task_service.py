"""任务管理核心业务逻辑。"""

from dataclasses import dataclass

from loguru import logger

from deskmind.core.events import AppEventBus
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
from deskmind.repositories.task_repository import TaskRepository


@dataclass(frozen=True)
class DashboardData:
    """首页仪表盘聚合数据结构。"""

    stats: DashboardStats
    recent_tasks: list[Task]
    recent_activities: list[TaskActivity]


class TaskService:
    """封装任务 CRUD、状态流转、动态记录与仪表盘聚合逻辑。"""

    def __init__(
        self,
        task_repo: TaskRepository,
        event_bus: AppEventBus | None = None,
    ) -> None:
        self.task_repo = task_repo
        self.event_bus = event_bus

    def create_task(self, payload: TaskCreate) -> Task:
        """创建新任务并记录创建动态。"""
        task = self.task_repo.create(payload)
        self.task_repo.add_activity(
            task_id=task.id,
            task_title=task.title,
            action="创建任务",
            detail=f"优先级：{task.priority.label}",
        )
        logger.info(f"新建任务 #{task.id}: {task.title}")
        if self.event_bus is not None:
            self.event_bus.task_created.emit(task.id)
            self.event_bus.tasks_changed.emit()
        return task

    def get_task(self, task_id: int) -> Task | None:
        """获取单个任务详情。"""
        return self.task_repo.get_by_id(task_id)

    def list_tasks(self, task_filter: TaskFilter | None = None) -> list[Task]:
        """按条件查询任务列表。"""
        return self.task_repo.list_tasks(task_filter)

    def update_task(self, task_id: int, payload: TaskUpdate) -> Task:
        """更新任务字段，并生成语义化任务动态。"""
        existing = self.task_repo.get_by_id(task_id)
        if existing is None:
            raise ValueError(f"任务 #{task_id} 不存在")

        updated = self.task_repo.update(task_id, payload)
        if updated is None:
            raise ValueError(f"任务 #{task_id} 更新失败")

        action, detail = self._describe_update(existing, updated)
        self.task_repo.add_activity(
            task_id=updated.id,
            task_title=updated.title,
            action=action,
            detail=detail,
        )
        logger.info(f"更新任务 #{updated.id}: {action} ({detail})")
        if self.event_bus is not None:
            self.event_bus.task_updated.emit(updated.id)
            self.event_bus.tasks_changed.emit()
        return updated

    def complete_task(self, task_id: int) -> Task:
        """快捷将任务标记为已完成。"""
        return self.update_task(task_id, TaskUpdate(status=TaskStatus.COMPLETED))

    def change_priority(self, task_id: int, priority: TaskPriority) -> Task:
        """快捷修改任务优先级。"""
        return self.update_task(task_id, TaskUpdate(priority=priority))

    def delete_task(self, task_id: int) -> bool:
        """删除任务（数据库外键会自动级联清理关联便签）。"""
        existing = self.task_repo.get_by_id(task_id)
        if existing is None:
            return False

        deleted = self.task_repo.delete(task_id)
        if deleted:
            self.task_repo.add_activity(
                task_id=None,
                task_title=existing.title,
                action="删除任务",
                detail=f"原状态：{existing.status.label}",
            )
            logger.info(f"删除任务 #{task_id}: {existing.title}")
            if self.event_bus is not None:
                self.event_bus.task_deleted.emit(task_id)
                self.event_bus.tasks_changed.emit()
                self.event_bus.notes_changed.emit()
        return deleted

    def get_dashboard_data(
        self, recent_limit: int = 8, activity_limit: int = 12
    ) -> DashboardData:
        """读取首页仪表盘统计、最近任务与最近动态。"""
        stats = self.task_repo.count_dashboard_stats()
        recent_tasks = self.task_repo.list_recent(limit=recent_limit)
        recent_activities = self.task_repo.list_recent_activities(limit=activity_limit)
        return DashboardData(
            stats=stats,
            recent_tasks=recent_tasks,
            recent_activities=recent_activities,
        )

    @staticmethod
    def _describe_update(old: Task, new: Task) -> tuple[str, str]:
        """根据变更内容生成人类可读的动态文案。"""
        if old.status != new.status:
            if new.status == TaskStatus.COMPLETED:
                return "完成任务", "状态变更为 已完成"
            return "变更状态", f"{old.status.label} → {new.status.label}"
        if old.priority != new.priority:
            return "调整优先级", f"{old.priority.label} → {new.priority.label}"
        changes: list[str] = []
        if old.title != new.title:
            changes.append("标题")
        if old.description != new.description:
            changes.append("描述")
        if old.due_at != new.due_at:
            changes.append("截止时间")
        if old.assigner != new.assigner:
            changes.append("分配人")
        detail = f"更新了{'、'.join(changes)}" if changes else "保存任务信息"
        return "编辑任务", detail
