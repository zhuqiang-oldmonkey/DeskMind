"""基于 RapidOCR (ONNXRuntime CPU) 的本地离线文字识别封装。

严格约束：
- 全程 CPU 本地离线推理，不联网、不上传任何截图或文字。
- 懒加载单例，避免拖慢 DeskMind 主程序启动速度。
"""

from dataclasses import dataclass
import threading
from typing import Any

import numpy as np


@dataclass(frozen=True)
class OcrTextBox:
    """单个 OCR 识别文本框（坐标相对于输入的 ROI 图像）。"""

    x1: int
    y1: int
    x2: int
    y2: int
    text: str
    score: float

    @property
    def width(self) -> int:
        return max(1, self.x2 - self.x1)

    @property
    def height(self) -> int:
        return max(1, self.y2 - self.y1)

    @property
    def x_center(self) -> float:
        return (self.x1 + self.x2) / 2.0

    @property
    def y_center(self) -> float:
        return (self.y1 + self.y2) / 2.0

    @property
    def bbox(self) -> tuple[int, int, int, int]:
        return (self.x1, self.y1, self.x2, self.y2)


class LocalOcrEngine:
    """线程安全的 RapidOCR 本地离线推理单例包装。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._engine: Any = None

    def _get_engine(self) -> Any:
        if self._engine is None:
            with self._lock:
                if self._engine is None:
                    from rapidocr_onnxruntime import RapidOCR

                    self._engine = RapidOCR()
        return self._engine

    def recognize(
        self,
        image_rgb: np.ndarray,
        min_score: float = 0.50,
    ) -> list[OcrTextBox]:
        """对内存中的 RGB 图像执行本地离线 OCR，返回按阅读顺序排序的文本框列表。"""
        if image_rgb is None or image_rgb.size == 0:
            return []
        if image_rgb.shape[0] < 8 or image_rgb.shape[1] < 8:
            return []

        # 对较窄/较矮的局部条带（如顶部会话标题条）补齐边缘留白，避免检测框在边界处裁切笔画
        pad = 16 if image_rgb.shape[0] < 96 else 0
        if pad > 0:
            edge_color = np.median(image_rgb[:2, :, :].reshape(-1, 3), axis=0).astype(
                np.uint8
            )
            padded = np.full(
                (image_rgb.shape[0] + pad * 2, image_rgb.shape[1] + pad * 2, 3),
                edge_color,
                dtype=np.uint8,
            )
            padded[pad : pad + image_rgb.shape[0], pad : pad + image_rgb.shape[1]] = (
                image_rgb
            )
            image_bgr = padded[:, :, ::-1].copy()
        else:
            # RapidOCR 内部按 OpenCV BGR 通道顺序处理
            image_bgr = image_rgb[:, :, ::-1].copy()

        engine = self._get_engine()
        with self._lock:
            result, _elapse = engine(image_bgr)

        if not result:
            return []

        boxes: list[OcrTextBox] = []
        for item in result:
            if not item or len(item) < 3:
                continue
            pts, raw_text, raw_score = item[0], item[1], item[2]
            text = str(raw_text or "").strip()
            try:
                score = float(raw_score)
            except (TypeError, ValueError):
                score = 0.0
            if not text or score < min_score:
                continue

            xs = [float(p[0]) - pad for p in pts]
            ys = [float(p[1]) - pad for p in pts]
            x1 = max(0, int(round(min(xs))))
            y1 = max(0, int(round(min(ys))))
            x2 = max(x1 + 1, int(round(max(xs))))
            y2 = max(y1 + 1, int(round(max(ys))))
            boxes.append(OcrTextBox(x1=x1, y1=y1, x2=x2, y2=y2, text=text, score=score))

        boxes.sort(key=lambda b: (b.y1, b.x1))
        return boxes


_DEFAULT_OCR_ENGINE = LocalOcrEngine()


def get_local_ocr_engine() -> LocalOcrEngine:
    """返回全局共享的本地 RapidOCR 实例。"""
    return _DEFAULT_OCR_ENGINE
