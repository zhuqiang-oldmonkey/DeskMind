"""Ollama 本地模型（Qwen3.5 4B）任务分析预留提供方。

重要约束（本轮）：
- 仅预留统一接口、Prompt 构造方法与 JSON 响应解析器，不自动发起推理请求。
- AI 输入严格限定为 OCR 识别后的文本/结构化消息，不上传原始截图。
- 输出结果永远带有 requires_user_confirmation=True，严禁误识别后自动创建任务。
"""

from __future__ import annotations

import json
from typing import Any

from deskmind.ai.base import BaseTaskAnalyzer
from deskmind.ai.models import (
    AiAnalysisResponse,
    OcrTaskAnalysisInput,
    TaskAnalysisCandidate,
)
from deskmind.models.task import TaskPriority


class OllamaProvider(BaseTaskAnalyzer):
    """对接本地 Ollama (Qwen3.5 4B) 的任务抽取预留接口。"""

    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        model: str = "qwen3.5:4b",
        enabled_for_execution: bool = False,
    ) -> None:
        self._base_url = (base_url or "http://localhost:11434").rstrip("/")
        self._model = (model or "qwen3.5:4b").strip()
        # 本轮默认关闭自动执行，待第六步验收启用
        self._enabled_for_execution = enabled_for_execution

    @property
    def provider_name(self) -> str:
        return "ollama"

    @property
    def base_url(self) -> str:
        return self._base_url

    @property
    def model_name(self) -> str:
        return self._model

    def build_prompt(self, ocr_input: OcrTaskAnalysisInput) -> str:
        """基于 OCR 结构化消息构造本地 Qwen3.5 4B 任务抽取提示词（仅文本，无图片）。"""
        lines: list[str] = []
        for idx, msg in enumerate(ocr_input.messages, start=1):
            ts = msg.timestamp or "null"
            sender = msg.sender or "null"
            low_flag = " [低置信度]" if msg.is_low_confidence else ""
            lines.append(
                f"{idx}. direction={msg.direction.value} | time={ts} | sender={sender}{low_flag} | text={msg.content}"
            )
        body = "\n".join(lines) if lines else ocr_input.raw_text.strip()
        return (
            "你是 DeskMind 本地工作任务抽取助手。请仅根据以下 OCR 识别出的聊天消息，"
            "判断是否包含明确的工作任务，并输出 JSON 数组，每项包含字段：\n"
            "is_work_task (bool), task_title (str), sender (str|null), raw_message (str), "
            "due_at (str|null, YYYY-MM-DD HH:MM), priority (low|normal|high|urgent), "
            "confidence (0~1 float), reason (str)。\n"
            "如果字段不确定，请返回 null，不要编造。\n\n"
            f"OCR 消息内容：\n{body}"
        )

    def parse_response_json(self, raw_json_text: str) -> list[TaskAnalysisCandidate]:
        """解析模型返回的结构化 JSON 字符串为待用户确认的任务候选列表。"""
        text = (raw_json_text or "").strip()
        if not text:
            return []
        payload: Any = json.loads(text)
        items = payload if isinstance(payload, list) else [payload]
        candidates: list[TaskAnalysisCandidate] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            raw_prio = str(item.get("priority") or "normal").strip().lower()
            try:
                priority = TaskPriority(raw_prio)
            except ValueError:
                priority = TaskPriority.NORMAL
            try:
                conf = float(item.get("confidence", 0.0))
            except (TypeError, ValueError):
                conf = 0.0
            conf = max(0.0, min(1.0, conf))
            candidates.append(
                TaskAnalysisCandidate(
                    is_work_task=bool(item.get("is_work_task", False)),
                    task_title=str(item.get("task_title") or "").strip(),
                    sender=(str(item["sender"]).strip() or None)
                    if item.get("sender") is not None
                    else None,
                    raw_message=str(item.get("raw_message") or "").strip(),
                    due_at=(str(item["due_at"]).strip() or None)
                    if item.get("due_at") is not None
                    else None,
                    priority=priority,
                    confidence=conf,
                    reason=str(item.get("reason") or "").strip(),
                    requires_user_confirmation=True,
                )
            )
        return candidates

    def analyze_ocr_result(
        self,
        ocr_input: OcrTaskAnalysisInput,
    ) -> AiAnalysisResponse:
        """预留分析入口：本轮不自动执行模型推理，返回明确的预留状态。"""
        _ = self.build_prompt(ocr_input)
        return AiAnalysisResponse(
            executed=False,
            provider=self.provider_name,
            model=self.model_name,
            candidates=[],
            requires_user_confirmation=True,
            status_message=(
                f"已预留本地 Ollama ({self.model_name} @ {self.base_url}) 任务分析接口："
                "本轮暂不自动执行 AI 推理，且后续 AI 识别结果也必须经用户确认后才创建任务。"
            ),
        )
