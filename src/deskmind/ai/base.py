"""AI 任务分析器抽象基类。"""

from __future__ import annotations

from abc import ABC, abstractmethod

from deskmind.ai.models import AiAnalysisResponse, OcrTaskAnalysisInput


class BaseTaskAnalyzer(ABC):
    """统一的任务分析提供方接口（后续可对接 Ollama / Gemini 等）。"""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """提供方标识（如 'ollama' / 'gemini'）。"""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """当前配置的模型名称。"""

    @abstractmethod
    def analyze_ocr_result(
        self,
        ocr_input: OcrTaskAnalysisInput,
    ) -> AiAnalysisResponse:
        """分析 OCR 结构化识别结果并输出待用户确认的任务候选列表。"""
