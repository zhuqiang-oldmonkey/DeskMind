"""桌面悬浮便签 Pydantic 数据模型。"""

from pydantic import BaseModel, Field

from deskmind.models.task import Task


class StickyNote(BaseModel):
    """持久化桌面便签实体模型。"""

    id: int
    task_id: int
    pos_x: int = 100
    pos_y: int = 100
    width: int = 300
    is_collapsed: bool = False
    is_visible: bool = True
    always_on_top: bool = True
    created_at: str
    updated_at: str


class StickyNoteCreate(BaseModel):
    """创建便签请求模型。"""

    task_id: int
    pos_x: int = 100
    pos_y: int = 100
    width: int = Field(default=300, ge=220, le=600)
    is_collapsed: bool = False
    is_visible: bool = True
    always_on_top: bool = True


class StickyNoteUpdate(BaseModel):
    """局部更新便签请求模型。"""

    pos_x: int | None = None
    pos_y: int | None = None
    width: int | None = Field(default=None, ge=220, le=600)
    is_collapsed: bool | None = None
    is_visible: bool | None = None
    always_on_top: bool | None = None


class StickyNoteWithTask(BaseModel):
    """便签及其关联任务的聚合视图模型，供 UI 直接渲染。"""

    note: StickyNote
    task: Task
