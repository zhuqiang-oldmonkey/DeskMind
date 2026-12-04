"""基于 RapidOCR (ONNXRuntime CPU) 的截图局部消息识别与版面结构化分析服务。

严格约束：
- 全程本地 CPU 离线推理，不联网、不上传图片或文字。
- 输入仅为内存 RGB 图像，不写入磁盘。
- 对低置信度文本与消息做显式标记。
- 无法确认发送人、时间或消息方向时，诚实返回 None 或 MessageDirection.UNKNOWN。
- 普通日志仅记录耗时、尺寸与条数统计，绝不记录聊天正文与发送人。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import importlib.util
import re
import time
from typing import Any

import numpy as np
from loguru import logger
from pydantic import BaseModel, Field

from deskmind.collectors.models import MessageDirection
from deskmind.collectors.ocr_engine import (
    LocalOcrEngine,
    OcrTextBox,
    get_local_ocr_engine,
)
from deskmind.collectors.wechat_ocr_parser import (
    _LineFeatures,
    _classify_direction,
    _estimate_canvas_bg,
    _looks_like_group_sender_line,
    _sample_avatar_contrast,
    _sample_bubble_bg,
    _should_merge_bubble_lines,
)

LOW_CONFIDENCE_THRESHOLD = 0.78
MIN_OCR_KEEP_SCORE = 0.35

# 扩展微信/通用聊天时间分割条正则（兼容 上午/下午/晚上/昨天/星期X/日期）
_CHAT_TIME_SEPARATOR_RE = re.compile(
    r"^(?:"
    r"(?:上午|下午|晚上|凌晨|中午)?\s*\d{1,2}:\d{2}"
    r"|(?:昨天|前天|今天|星期[一二三四五六日天]|周[一二三四五六日天])\s*(?:上午|下午|晚上|凌晨|中午)?\s*\d{1,2}:\d{2}"
    r"|\d{4}[年/-]\d{1,2}[月/-]\d{1,2}日?(?:\s+(?:上午|下午|晚上|凌晨|中午)?\s*\d{1,2}:\d{2})?"
    r"|\d{1,2}月\d{1,2}日(?:\s+(?:上午|下午|晚上|凌晨|中午)?\s*\d{1,2}:\d{2})?"
    r")$"
)

_CHAT_NOISE_SUBSTRINGS: tuple[str, ...] = (
    "查看更多消息",
    "以上是历史消息",
    "以下为新消息",
    "撤回了一条消息",
    "拍了拍",
    "开启了朋友验证",
    "你们已经成为好友",
)


@dataclass(frozen=True)
class OcrEngineStatus:
    """本地 RapidOCR 引擎可用性与安装提示状态。"""

    available: bool
    rapidocr_installed: bool
    onnxruntime_installed: bool
    engine_name: str = "RapidOCR (ONNXRuntime CPU)"
    status_label: str = "未检测"
    install_hint: str = ""
    detail: str = ""


class OcrLineItem(BaseModel):
    """单行 OCR 原始识别结果（含坐标、置信度与低置信度标记）。"""

    text: str
    bbox: tuple[int, int, int, int]
    score: float
    is_low_confidence: bool = False


class StructuredChatMessage(BaseModel):
    """截图局部区域结构化后的单条聊天消息。"""

    content: str
    sender: str | None = None
    timestamp: str | None = None
    direction: MessageDirection = MessageDirection.UNKNOWN
    confidence: float = 0.0
    min_line_confidence: float = 0.0
    is_low_confidence: bool = False
    low_confidence_segments: list[str] = Field(default_factory=list)
    bbox: tuple[int, int, int, int] | None = None
    confidence_note: str = ""
    line_count: int = 1


class ScreenshotOcrResult(BaseModel):
    """一次快捷截图本地 OCR 的完整结构化输出（纯文本/坐标，不含落盘路径）。"""

    ok: bool = False
    captured_at: str = ""
    image_width: int = 0
    image_height: int = 0
    logical_rect: tuple[int, int, int, int] = (0, 0, 0, 0)
    dpr: float = 1.0
    screen_names: list[str] = Field(default_factory=list)
    elapsed_ms: float = 0.0
    low_confidence_threshold: float = LOW_CONFIDENCE_THRESHOLD
    ocr_lines: list[OcrLineItem] = Field(default_factory=list)
    messages: list[StructuredChatMessage] = Field(default_factory=list)
    raw_text: str = ""
    low_confidence_count: int = 0
    engine_name: str = "RapidOCR (ONNXRuntime CPU)"
    error: str = ""
    install_hint: str = ""


def check_ocr_engine_status() -> OcrEngineStatus:
    """只读检查 rapidocr-onnxruntime 与 onnxruntime 本地安装状态。"""
    rapid_ok = importlib.util.find_spec("rapidocr_onnxruntime") is not None
    onnx_ok = importlib.util.find_spec("onnxruntime") is not None
    available = rapid_ok and onnx_ok
    if available:
        return OcrEngineStatus(
            available=True,
            rapidocr_installed=True,
            onnxruntime_installed=True,
            status_label="就绪（本地 CPU）",
            install_hint="",
            detail="RapidOCR + ONNXRuntime 已安装，离线本地 CPU 推理可用。",
        )
    missing: list[str] = []
    if not rapid_ok:
        missing.append("rapidocr-onnxruntime")
    if not onnx_ok:
        missing.append("onnxruntime")
    hint = "pip install rapidocr-onnxruntime"
    return OcrEngineStatus(
        available=False,
        rapidocr_installed=rapid_ok,
        onnxruntime_installed=onnx_ok,
        status_label="未安装",
        install_hint=hint,
        detail=f"缺少本地 OCR 依赖：{', '.join(missing)}。请执行 `{hint}` 后重试。",
    )


def _is_probable_avatar_watermark(
    box: OcrTextBox,
    roi_w: int,
    x_left_r: float,
    x_right_r: float,
) -> bool:
    """仅在较宽聊天区域中过滤落于左右头像块内部的极小误识别字符，避免误删窄裁切正文。"""
    if roi_w < 300:
        return False
    in_avatar_strip = x_right_r <= 0.105 or x_left_r >= 0.895
    if not in_avatar_strip:
        return False
    # 若本身宽度很小且处于极端头像带内，判定为头像文字水印
    return box.width <= max(48, int(roi_w * 0.095))


def _merge_line_texts(boxes: list[OcrTextBox]) -> str:
    parts: list[str] = []
    for b in boxes:
        seg = b.text.strip()
        if not seg:
            continue
        if parts and parts[-1][-1].isascii() and seg[0].isascii():
            parts.append(" " + seg)
        else:
            parts.append(seg)
    return "".join(parts)


def analyze_screenshot_chat_layout(
    image_rgb: np.ndarray,
    boxes: list[OcrTextBox],
    low_confidence_threshold: float = LOW_CONFIDENCE_THRESHOLD,
) -> list[StructuredChatMessage]:
    """对用户框选的聊天截图 OCR 框进行版面分析（时间条、群聊发送人、多行合并、方向与低置信度标记）。"""
    if not boxes or image_rgb is None or image_rgb.size == 0:
        return []

    roi_h, roi_w = image_rgb.shape[:2]
    if roi_w <= 0 or roi_h <= 0:
        return []

    canvas_bg = _estimate_canvas_bg(image_rgb)
    heights = [b.height for b in boxes if b.height > 4]
    median_h = float(np.median(heights)) if heights else 20.0

    # 按阅读顺序排序（行中心相近时按 x1 排序，防止轻微倾斜导致同气泡同行错序）
    ordered_boxes = sorted(boxes, key=lambda b: (b.y1, b.x1))

    timeline_items: list[tuple[str, Any]] = []
    for box in ordered_boxes:
        text = box.text.strip()
        if not text:
            continue
        if any(noise in text for noise in _CHAT_NOISE_SUBSTRINGS):
            continue

        x_left_r = box.x1 / roi_w
        x_right_r = box.x2 / roi_w
        x_center_r = box.x_center / roi_w

        # 时间分割条：允许在宽截图居中，或在用户单条紧裁切时靠中上部出现
        if _CHAT_TIME_SEPARATOR_RE.match(text) and (
            0.15 <= x_center_r <= 0.85 or roi_w < 260
        ):
            timeline_items.append(("time", text))
            continue

        if _is_probable_avatar_watermark(box, roi_w, x_left_r, x_right_r):
            continue

        bg_rgb, is_green, bg_diff = _sample_bubble_bg(image_rgb, box, canvas_bg)
        left_av, right_av = _sample_avatar_contrast(image_rgb, box.y1, box.y2, canvas_bg)
        prelim_dir, _ = _classify_direction(
            x_left_r, x_right_r, is_green, bg_diff, left_av, right_av
        )
        timeline_items.append(
            (
                "line",
                _LineFeatures(
                    box=box,
                    x_left_ratio=x_left_r,
                    x_right_ratio=x_right_r,
                    x_center_ratio=x_center_r,
                    is_green_bubble=is_green,
                    bg_rgb=bg_rgb,
                    bg_diff_from_canvas=bg_diff,
                    left_avatar_contrast=left_av,
                    right_avatar_contrast=right_av,
                    preliminary_direction=prelim_dir,
                ),
            )
        )

    messages: list[StructuredChatMessage] = []
    current_timestamp: str | None = None
    pending_lines: list[_LineFeatures] = []

    def _build_structured(
        group: list[_LineFeatures],
        ts: str | None,
        detected_sender: str | None,
    ) -> StructuredChatMessage:
        x1 = min(item.box.x1 for item in group)
        y1 = min(item.box.y1 for item in group)
        x2 = max(item.box.x2 for item in group)
        y2 = max(item.box.y2 for item in group)

        x_left_r = x1 / roi_w
        x_right_r = x2 / roi_w
        any_green = any(item.is_green_bubble for item in group)
        max_bg_diff = max(item.bg_diff_from_canvas for item in group)

        left_av, right_av = _sample_avatar_contrast(
            image_rgb, y1, min(y2, y1 + 38), canvas_bg
        )
        direction, cue_summary = _classify_direction(
            x_left_ratio=x_left_r,
            x_right_ratio=x_right_r,
            is_green=any_green,
            bg_diff_from_canvas=max_bg_diff,
            left_avatar=left_av,
            right_avatar=right_av,
        )

        # 检测到明确群聊昵称行且无绿气泡冲突，强化为 incoming
        if detected_sender and direction == MessageDirection.UNKNOWN and not any_green:
            direction = MessageDirection.INCOMING
            cue_summary = f"群昵称+{cue_summary}"

        # 诚实原则：无法确认的发送人返回 None；确认是自己绿气泡/右头像发出时标记“我”
        sender: str | None = detected_sender
        if direction == MessageDirection.OUTGOING and not sender:
            sender = "我"
        elif direction == MessageDirection.UNKNOWN and not detected_sender:
            sender = None

        content = _merge_line_texts([item.box for item in group])
        scores = [float(item.box.score) for item in group]
        avg_score = sum(scores) / len(scores)
        min_score = min(scores)
        low_segs = [
            item.box.text.strip()
            for item in group
            if float(item.box.score) < low_confidence_threshold
        ]
        is_low = bool(low_segs) or avg_score < low_confidence_threshold

        note = f"本地OCR({cue_summary})"
        if is_low:
            note += " · 含低置信度内容"

        return StructuredChatMessage(
            content=content,
            sender=sender,
            timestamp=ts,
            direction=direction,
            confidence=round(avg_score, 3),
            min_line_confidence=round(min_score, 3),
            is_low_confidence=is_low,
            low_confidence_segments=low_segs,
            bbox=(x1, y1, x2, y2),
            confidence_note=note,
            line_count=len(group),
        )

    def _flush_segment(lines: list[_LineFeatures], ts: str | None) -> None:
        if not lines:
            return
        idx = 0
        n = len(lines)
        while idx < n:
            cur = lines[idx]
            detected_sender: str | None = None

            if idx + 1 < n and _looks_like_group_sender_line(
                cur, lines[idx + 1], roi_w, median_h
            ):
                detected_sender = cur.box.text.strip()
                idx += 1
                cur = lines[idx]

            group: list[_LineFeatures] = [cur]
            while idx + 1 < n and _should_merge_bubble_lines(
                group[-1], lines[idx + 1], roi_w, median_h
            ):
                idx += 1
                group.append(lines[idx])

            messages.append(_build_structured(group, ts, detected_sender))
            idx += 1

    for kind, payload in timeline_items:
        if kind == "time":
            _flush_segment(pending_lines, current_timestamp)
            pending_lines = []
            current_timestamp = str(payload)
        else:
            pending_lines.append(payload)

    _flush_segment(pending_lines, current_timestamp)
    return messages


class ScreenshotOcrService:
    """面向快捷截图区域的本地 RapidOCR 识别与结构化分析服务。"""

    def __init__(
        self,
        engine: LocalOcrEngine | None = None,
        low_confidence_threshold: float = LOW_CONFIDENCE_THRESHOLD,
        min_keep_score: float = MIN_OCR_KEEP_SCORE,
    ) -> None:
        self._engine = engine or get_local_ocr_engine()
        self.low_confidence_threshold = low_confidence_threshold
        self.min_keep_score = min_keep_score

    def engine_status(self) -> OcrEngineStatus:
        """返回当前本地 RapidOCR 引擎状态。"""
        return check_ocr_engine_status()

    def recognize_image(
        self,
        image_rgb: np.ndarray,
        logical_rect: tuple[int, int, int, int] = (0, 0, 0, 0),
        dpr: float = 1.0,
        screen_names: list[str] | None = None,
    ) -> ScreenshotOcrResult:
        """对内存中的局部截图执行本地 CPU OCR 与聊天版面结构化分析。"""
        started = time.monotonic()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if image_rgb is None or image_rgb.size == 0 or image_rgb.ndim != 3:
            return ScreenshotOcrResult(
                ok=False,
                captured_at=now_str,
                logical_rect=logical_rect,
                dpr=dpr,
                screen_names=list(screen_names or []),
                elapsed_ms=(time.monotonic() - started) * 1000.0,
                error="截图图像数据为空，无法识别",
            )

        h, w = int(image_rgb.shape[0]), int(image_rgb.shape[1])

        # 检查 RapidOCR 是否可用（支持测试中注入自定义 mock engine）
        if self._engine is get_local_ocr_engine():
            status = check_ocr_engine_status()
            if not status.available:
                return ScreenshotOcrResult(
                    ok=False,
                    captured_at=now_str,
                    image_width=w,
                    image_height=h,
                    logical_rect=logical_rect,
                    dpr=dpr,
                    screen_names=list(screen_names or []),
                    elapsed_ms=(time.monotonic() - started) * 1000.0,
                    error=status.detail,
                    install_hint=status.install_hint,
                )

        try:
            boxes = self._engine.recognize(image_rgb, min_score=self.min_keep_score)
        except ImportError:
            status = check_ocr_engine_status()
            return ScreenshotOcrResult(
                ok=False,
                captured_at=now_str,
                image_width=w,
                image_height=h,
                logical_rect=logical_rect,
                dpr=dpr,
                screen_names=list(screen_names or []),
                elapsed_ms=(time.monotonic() - started) * 1000.0,
                error=status.detail or "未安装 rapidocr-onnxruntime，请执行：pip install rapidocr-onnxruntime",
                install_hint=status.install_hint or "pip install rapidocr-onnxruntime",
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("局部截图本地 OCR 执行失败: {}", type(exc).__name__)
            return ScreenshotOcrResult(
                ok=False,
                captured_at=now_str,
                image_width=w,
                image_height=h,
                logical_rect=logical_rect,
                dpr=dpr,
                screen_names=list(screen_names or []),
                elapsed_ms=(time.monotonic() - started) * 1000.0,
                error=f"本地 OCR 推理失败：{exc}",
            )

        ocr_lines = [
            OcrLineItem(
                text=b.text,
                bbox=b.bbox,
                score=round(float(b.score), 3),
                is_low_confidence=float(b.score) < self.low_confidence_threshold,
            )
            for b in boxes
        ]
        messages = analyze_screenshot_chat_layout(
            image_rgb=image_rgb,
            boxes=boxes,
            low_confidence_threshold=self.low_confidence_threshold,
        )
        low_count = sum(1 for item in ocr_lines if item.is_low_confidence)
        raw_text = "\n".join(item.text for item in ocr_lines)
        elapsed_ms = round((time.monotonic() - started) * 1000.0, 1)

        # 隐私约束：普通日志严禁记录完整聊天正文与发送人，仅记录元数据摘要
        logger.info(
            "快捷截图本地 OCR 完成: size={}x{} lines={} messages={} low_conf={} elapsed={:.0f}ms",
            w,
            h,
            len(ocr_lines),
            len(messages),
            low_count,
            elapsed_ms,
        )

        return ScreenshotOcrResult(
            ok=True,
            captured_at=now_str,
            image_width=w,
            image_height=h,
            logical_rect=logical_rect,
            dpr=dpr,
            screen_names=list(screen_names or []),
            elapsed_ms=elapsed_ms,
            low_confidence_threshold=self.low_confidence_threshold,
            ocr_lines=ocr_lines,
            messages=messages,
            raw_text=raw_text,
            low_confidence_count=low_count,
        )
