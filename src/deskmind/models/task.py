"""任务与仪表盘统计相关 Pydantic 数据模型。"""

from enum import Enum

from pydantic import BaseModel, Field, field_validator

from deskmind.utils.datetime_utils import DATETIME_FORMAT, parse_datetime


class TaskPriority(str, Enum):
    """任务优先级枚举。"""

    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"

    @property
    def label(self) -> str:
        """返回中文展示名称。"""
        mapping = {
            TaskPriority.LOW: "低",
            TaskPriority.NORMAL: "普通",
            TaskPriority.HIGH: "高",
            TaskPriority.URGENT: "紧急",
        }
        return mapping[self]

    @property
    def color(self) -> str:
        """返回对应优先级强调色（Hex）。"""
        mapping = {
            TaskPriority.LOW: "#64748B",
            TaskPriority.NORMAL: "#3B82F6",
            TaskPriority.HIGH: "#F59E0B",
            TaskPriority.URGENT: "#EF4444",
        }
        return mapping[self]


class TaskStatus(str, Enum):
    """任务状态枚举。"""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"

    @property
    def label(self) -> str:
        """返回中文展示名称。"""
        mapping = {
            TaskStatus.PENDING: "待处理",
            TaskStatus.IN_PROGRESS: "进行中",
            TaskStatus.COMPLETED: "已完成",
            TaskStatus.CANCELLED: "已取消",
        }
        return mapping[self]

    @property
    def color(self) -> str:
        """返回对应状态展示色（Hex）。"""
        mapping = {
            TaskStatus.PENDING: "#F59E0B",
            TaskStatus.IN_PROGRESS: "#38BDF8",
            TaskStatus.COMPLETED: "#22C55E",
            TaskStatus.CANCELLED: "#94A3B8",
        }
        return mapping[self]


# 来源软件代码与中文名称映射（第二阶段监控接入时沿用）
SOURCE_APP_LABELS: dict[str, str] = {
    "manual": "手动创建",
    "wechat": "微信 PC",
    "qq": "QQ",
    "dingtalk": "钉钉",
    "feishu": "飞书",
}


def _validate_due_at_value(value: str | None) -> str | None:
    """校验截止时间格式并标准化。"""
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    parsed = parse_datetime(text)
    if parsed is None:
        raise ValueError(f"截止时间格式无效，请使用 {DATETIME_FORMAT}")
    return parsed.strftime(DATETIME_FORMAT)


class Task(BaseModel):
    """持久化任务完整模型，对应全部 10 个核心字段。"""

    id: int
    title: str
    description: str = ""
    source_app: str = "manual"
    assigner: str = ""
    due_at: str | None = None
    priority: TaskPriority = TaskPriority.NORMAL
    status: TaskStatus = TaskStatus.PENDING
    created_at: str
    updated_at: str

    @property
    def source_label(self) -> str:
        """返回来源软件的中文标签。"""
        return SOURCE_APP_LABELS.get(self.source_app, self.source_app or "手动创建")


class TaskCreate(BaseModel):
    """创建任务输入校验模型。"""

    title: str = Field(..., min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)
    source_app: str = Field(default="manual", max_length=50)
    assigner: str = Field(default="", max_length=100)
    due_at: str | None = None
    priority: TaskPriority = TaskPriority.NORMAL
    status: TaskStatus = TaskStatus.PENDING
    create_sticky_note: bool = False

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("任务标题不能为空")
        return cleaned

    @field_validator("description", "source_app", "assigner")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("due_at")
    @classmethod
    def validate_due_at(cls, value: str | None) -> str | None:
        return _validate_due_at_value(value)


class TaskUpdate(BaseModel):
    """更新任务输入校验模型（支持局部字段更新）。"""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    source_app: str | None = Field(default=None, max_length=50)
    assigner: str | None = Field(default=None, max_length=100)
    due_at: str | None = None
    clear_due_at: bool = False
    priority: TaskPriority | None = None
    status: TaskStatus | None = None

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("任务标题不能为空")
        return cleaned

    @field_validator("description", "source_app", "assigner")
    @classmethod
    def strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip()

    @field_validator("due_at")
    @classmethod
    def validate_due_at(cls, value: str | None) -> str | None:
        return _validate_due_at_value(value)


class TaskFilter(BaseModel):
    """任务列表筛选条件。"""

    status: TaskStatus | None = None
    priority: TaskPriority | None = None
    keyword: str = ""

    @field_validator("keyword")
    @classmethod
    def strip_keyword(cls, value: str) -> str:
        return value.strip()


class TaskActivity(BaseModel):
    """任务动态记录模型，用于首页“最近任务动态”展示。"""

    id: int
    task_id: int | None = None
    task_title: str
    action: str
    detail: str = ""
    created_at: str


class DashboardStats(BaseModel):
    """首页仪表盘统计数据。"""

    today_count: int = 0
    pending_count: int = 0
    completed_count: int = 0
    overdue_count: int = 0
