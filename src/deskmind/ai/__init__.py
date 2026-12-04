"""AI 任务分析统一预留接口包（输入仅限本地 OCR 文本结果，不上传图片，不自动建任务）。"""

from deskmind.ai.base import BaseTaskAnalyzer
from deskmind.ai.models import (
    AiAnalysisResponse,
    OcrTaskAnalysisInput,
    TaskAnalysisCandidate,
)
from deskmind.ai.ollama_provider import OllamaProvider

__all__ = [
    "AiAnalysisResponse",
    "BaseTaskAnalyzer",
    "OcrTaskAnalysisInput",
    "OllamaProvider",
    "TaskAnalysisCandidate",
]
