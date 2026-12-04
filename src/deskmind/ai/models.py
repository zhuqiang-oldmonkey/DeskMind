"""AI 任务识别输入/输出数据模型（仅接收 OCR 文本结果，强制用户确认）。"""

from __future__ import annotations

from pydantic import BaseModel, Field

from deskmind.capture.ocr_service import ScreenshotOcrResult, StructuredChatMessage
from deskmind.models.task import TaskPriority


class OcrTaskAnalysisInput(BaseModel):
    """传给本地/云端 AI 的统一输入模型（严格只包含 OCR 结构化文本，不含任何图片数据）。"""

    captured_at: str = ""
    source_hint: str = "wechat_quick_capture"
    raw_text: str = ""
    messages: list[StructuredChatMessage] = Field(default_factory=list)
    low_confidence_count: int = 0

    @classmethod
    def from_ocr_result(
        cls,
        result: ScreenshotOcrResult,
        source_hint: str = "wechat_quick_capture",
    ) -> "OcrTaskAnalysisInput":
        return cls(
            captured_at=result.captured_at,
            source_hint=source_hint,
            raw_text=result.raw_text,
            messages=list(result.messages),
            low_confidence_count=result.low_confidence_count,
        )


class TaskAnalysisCandidate(BaseModel):
    """AI 判断单条工作任务的结构化输出（必须经过用户确认，禁止自动创建任务）。"""

    is_work_task: bool = False
    task_title: str = ""
    sender: str | None = None
    raw_message: str = ""
    due_at: str | None = None
    priority: TaskPriority = TaskPriority.NORMAL
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    reason: str = ""
    requires_user_confirmation: bool = True


class AiAnalysisResponse(BaseModel):
    """AI 分析调用返回封装。"""

    executed: bool = False
    provider: str = "ollama"
    model: str = ""
    candidates: list[TaskAnalysisCandidate] = Field(default_factory=list)
    requires_user_confirmation: bool = True
    status_message: str = ""
