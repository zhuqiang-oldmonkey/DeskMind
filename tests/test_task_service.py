"""TaskService 业务逻辑单元测试。"""

from datetime import timedelta

import pytest
from pydantic import ValidationError

from deskmind.core.events import AppEventBus
from deskmind.models.task import (
    TaskCreate,
    TaskFilter,
    TaskPriority,
    TaskStatus,
    TaskUpdate,
)
from deskmind.services.task_service import TaskService
from deskmind.utils.datetime_utils import format_datetime, now_dt


def test_task_crud_and_signals(
    task_service: TaskService, event_bus: AppEventBus
) -> None:
    """验证任务创建、读取、编辑、完成、优先级修改、删除与事件发射。"""
    created_ids: list[int] = []
    updated_ids: list[int] = []
    deleted_ids: list[int] = []

    event_bus.task_created.connect(created_ids.append)
    event_bus.task_updated.connect(updated_ids.append)
    event_bus.task_deleted.connect(deleted_ids.append)

    # 创建
    task = task_service.create_task(
        TaskCreate(
            title="整理第一阶段交付文档",
            description="包含架构说明与安装指南",
            priority=TaskPriority.HIGH,
            due_at=format_datetime(now_dt() + timedelta(hours=3)),
            assigner="项目经理",
        )
    )
    assert task.id > 0
    assert task.title == "整理第一阶段交付文档"
    assert task.priority == TaskPriority.HIGH
    assert task.status == TaskStatus.PENDING
    assert created_ids == [task.id]

    # 编辑
    edited = task_service.update_task(
        task.id,
        TaskUpdate(title="整理第一阶段完整交付文档", description="更新描述"),
    )
    assert edited.title == "整理第一阶段完整交付文档"
    assert edited.description == "更新描述"
    assert updated_ids == [task.id]

    # 修改优先级
    reprioritized = task_service.change_priority(task.id, TaskPriority.URGENT)
    assert reprioritized.priority == TaskPriority.URGENT

    # 标记完成
    completed = task_service.complete_task(task.id)
    assert completed.status == TaskStatus.COMPLETED

    # 删除
    assert task_service.delete_task(task.id) is True
    assert task_service.get_task(task.id) is None
    assert deleted_ids == [task.id]


def test_task_filtering_and_validation(task_service: TaskService) -> None:
    """验证按状态、优先级、关键字筛选及标题校验。"""
    with pytest.raises(ValidationError):
        TaskCreate(title="   ")

    task_service.create_task(
        TaskCreate(title="紧急缺陷修复", priority=TaskPriority.URGENT)
    )
    t2 = task_service.create_task(
        TaskCreate(title="普通周报撰写", priority=TaskPriority.NORMAL)
    )
    task_service.complete_task(t2.id)

    urgent_pending = task_service.list_tasks(
        TaskFilter(status=TaskStatus.PENDING, priority=TaskPriority.URGENT)
    )
    assert len(urgent_pending) == 1
    assert urgent_pending[0].title == "紧急缺陷修复"

    keyword_match = task_service.list_tasks(TaskFilter(keyword="周报"))
    assert len(keyword_match) == 1
    assert keyword_match[0].id == t2.id


def test_dashboard_stats_and_activities(task_service: TaskService) -> None:
    """验证仪表盘今日、待完成、已完成、已逾期统计与动态记录。"""
    now = now_dt()
    # 逾期未完成任务
    task_service.create_task(
        TaskCreate(
            title="昨日逾期任务",
            due_at=format_datetime(now - timedelta(days=1)),
        )
    )
    # 今日完成任务
    done = task_service.create_task(
        TaskCreate(
            title="今日已完成任务",
            due_at=format_datetime(now + timedelta(hours=1)),
        )
    )
    task_service.complete_task(done.id)

    dashboard = task_service.get_dashboard_data()
    assert dashboard.stats.today_count >= 1
    assert dashboard.stats.pending_count == 1
    assert dashboard.stats.completed_count == 1
    assert dashboard.stats.overdue_count == 1
    assert len(dashboard.recent_tasks) == 2
    assert len(dashboard.recent_activities) >= 3
