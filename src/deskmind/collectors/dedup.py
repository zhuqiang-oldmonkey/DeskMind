"""微信 OCR 增量变化检测与顺序感知去重模块。

设计要点：
1. 画面缩略像素指纹对比：消息区未发生变化时直接跳过 OCR，节省 CPU；
2. 首次启动建立历史基线：不把历史可见消息全部误报为新增消息；
3. 顺序后缀-前缀重叠对齐去重：绝不仅按正文集合去重，同一用户连续两次发送相同内容（如连续两条“收到”）
   能够准确识别第二条为新增，同时容忍旧气泡 1~2 字符 OCR 抖动避免误报。
"""

from dataclasses import dataclass
from difflib import SequenceMatcher
import re

import cv2
import numpy as np

from deskmind.collectors.models import VisibleMessage

_WS_RE = re.compile(r"\s+")


def _normalize_text(text: str) -> str:
    return _WS_RE.sub("", text.strip().lower())


def _messages_equivalent(a: VisibleMessage, b: VisibleMessage) -> bool:
    """判断前后两帧中的两个消息条目是否对应同一条历史气泡。"""
    if a.direction != b.direction:
        return False
    if a.sender and b.sender and a.sender != b.sender:
        return False
    na = _normalize_text(a.content)
    nb = _normalize_text(b.content)
    if na == nb:
        return True
    if not na or not nb:
        return False
    # 容忍长文本在相邻帧中极轻微的 OCR 1 字抖动
    min_len = min(len(na), len(nb))
    if min_len >= 6 and SequenceMatcher(None, na, nb).ratio() >= 0.88:
        return True
    return False


class FrameChangeDetector:
    """基于局部消息区缩略图像素差的轻量静止帧跳过器。"""

    def __init__(self, diff_threshold: float = 1.6) -> None:
        self.diff_threshold = diff_threshold
        self._last_thumb: np.ndarray | None = None
        self._last_shape: tuple[int, int] | None = None

    def reset(self) -> None:
        self._last_thumb = None
        self._last_shape = None

    def has_changed(self, roi_rgb: np.ndarray) -> tuple[bool, float]:
        """返回 (是否发生变化, 平均像素差异分值)。首次调用始终返回 True。"""
        if roi_rgb is None or roi_rgb.size == 0:
            return (False, 0.0)
        h, w = roi_rgb.shape[:2]
        gray = cv2.cvtColor(roi_rgb, cv2.COLOR_RGB2GRAY)
        thumb = cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)

        if self._last_thumb is None or self._last_shape != (h, w):
            self._last_thumb = thumb
            self._last_shape = (h, w)
            return (True, 255.0)

        diff = float(np.abs(thumb - self._last_thumb).mean())
        if diff >= self.diff_threshold:
            self._last_thumb = thumb
            return (True, diff)
        return (False, diff)


@dataclass
class DedupUpdate:
    """单次增量比对结果。"""

    is_baseline: bool
    baseline_count: int
    new_messages: list[VisibleMessage]
    note: str = ""


class IncrementalMessageTracker:
    """支持首次历史基线与重复内容保留的顺序感知增量去重器。"""

    def __init__(self) -> None:
        self._baseline_ready: bool = False
        self._conversation_key: str = ""
        self._last_visible: list[VisibleMessage] = []

    @property
    def baseline_ready(self) -> bool:
        return self._baseline_ready

    def reset(self) -> None:
        self._baseline_ready = False
        self._conversation_key = ""
        self._last_visible = []

    def update(
        self,
        messages: list[VisibleMessage],
        conversation_key: str = "",
    ) -> DedupUpdate:
        """比对当前可见消息序列，首次建立基线，后续仅产出真正新增的尾部消息。"""
        norm_conv = conversation_key.strip()

        # 切换会话或首次启动监听：重建历史基线，绝不把整屏历史当作新消息
        if not self._baseline_ready or (
            norm_conv and self._conversation_key and norm_conv != self._conversation_key
        ):
            self._baseline_ready = True
            self._conversation_key = norm_conv
            self._last_visible = list(messages)
            reason = (
                f"切换会话至「{norm_conv}」，已重建历史基线（{len(messages)} 条）"
                if norm_conv and self._conversation_key
                else f"已建立历史消息基线（{len(messages)} 条），后续仅上报新增消息"
            )
            return DedupUpdate(
                is_baseline=True,
                baseline_count=len(messages),
                new_messages=[],
                note=reason,
            )

        if norm_conv and not self._conversation_key:
            self._conversation_key = norm_conv

        if not messages:
            return DedupUpdate(
                is_baseline=False,
                baseline_count=len(self._last_visible),
                new_messages=[],
                note="当前画面未识别到消息",
            )

        prev = self._last_visible
        curr = list(messages)

        if not prev:
            # 基线本身为空，之后出现的第一批消息属于新增
            self._last_visible = curr
            return DedupUpdate(
                is_baseline=False,
                baseline_count=0,
                new_messages=curr,
                note=f"检测到 {len(curr)} 条新增消息",
            )

        # 1. 检测完全一致（或仅 OCR 微小抖动）
        if len(prev) == len(curr) and all(
            _messages_equivalent(p, c) for p, c in zip(prev, curr)
        ):
            self._last_visible = curr
            return DedupUpdate(
                is_baseline=False,
                baseline_count=len(curr),
                new_messages=[],
                note="可见消息无新增变化",
            )

        # 2. 检测用户向上回滚查看历史（当前序列的尾部匹配了旧序列的前段，无新尾部）
        if self._is_scrolled_up_history(prev, curr):
            return DedupUpdate(
                is_baseline=False,
                baseline_count=len(prev),
                new_messages=[],
                note="检测到向上翻阅历史消息，未触发新增误报",
            )

        # 3. 寻找最长重叠 k：prev[-k:] 与 curr[:k] 顺序等价
        # 注意：若前帧为 ["A", "收到"]，新帧又发了一条 ["A", "收到", "收到"]，
        # 最大重叠 k=2 (prev[-2:] == curr[:2])，于是 curr[2:] = ["收到"] 被精准检出！
        overlap = self._longest_suffix_prefix_overlap(prev, curr)
        if overlap > 0:
            new_msgs = curr[overlap:]
            self._last_visible = curr
            return DedupUpdate(
                is_baseline=False,
                baseline_count=len(curr),
                new_messages=new_msgs,
                note=(
                    f"检测到 {len(new_msgs)} 条新增消息"
                    if new_msgs
                    else "可见消息无新增变化"
                ),
            )

        # 4. 极端情况：新消息过多导致整屏完全滚走（k=0），仅把非空尾部作为新增并更新窗口
        self._last_visible = curr
        return DedupUpdate(
            is_baseline=False,
            baseline_count=len(curr),
            new_messages=curr,
            note=f"画面完全滚动，检测到 {len(curr)} 条新增可见消息",
        )

    @staticmethod
    def _longest_suffix_prefix_overlap(
        prev: list[VisibleMessage], curr: list[VisibleMessage]
    ) -> int:
        max_k = min(len(prev), len(curr))
        for k in range(max_k, 0, -1):
            tail = prev[-k:]
            head = curr[:k]
            if all(_messages_equivalent(a, b) for a, b in zip(tail, head)):
                return k
        return 0

    @staticmethod
    def _is_scrolled_up_history(
        prev: list[VisibleMessage], curr: list[VisibleMessage]
    ) -> bool:
        """若 curr 的尾部与 prev 的开头存在明显重叠（但不是完全相等），说明在向上翻历史。"""
        max_k = min(len(prev), len(curr))
        for k in range(max_k, 1, -1):
            if k == len(curr) and len(curr) < len(prev):
                # curr 是 prev 的前缀
                if all(_messages_equivalent(a, b) for a, b in zip(prev[:k], curr)):
                    return True
            if all(_messages_equivalent(a, b) for a, b in zip(prev[:k], curr[-k:])):
                if not all(_messages_equivalent(a, b) for a, b in zip(prev[-k:], curr[:k])):
                    return True
        return False
