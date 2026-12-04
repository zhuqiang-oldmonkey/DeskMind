"""微信 PC 4.x 局部消息区 OCR 版面解析器。

核心能力：
1. 识别居中时间分割条并关联到后续消息；
2. 综合气泡水平位置、微信气泡背景色、左右头像条对比度三类信号判定消息方向，
   证据不足或相互冲突时严格返回 MessageDirection.UNKNOWN；
3. 自动合并同一气泡内的多行文本，避免长消息被拆碎；
4. 识别群聊中气泡上方紧邻的发送人昵称行（无法确认时诚实留空）。
"""

from dataclasses import dataclass
import re

import numpy as np

from deskmind.collectors.models import MessageDirection, VisibleMessage
from deskmind.collectors.ocr_engine import OcrTextBox

# 微信时间分割条匹配（兼容 HH:MM、昨天/前天/星期X、中文年月日、斜杠日期）
_WECHAT_TIME_RE = re.compile(
    r"^(?:"
    r"\d{1,2}:\d{2}"
    r"|(?:昨天|前天|今天|星期[一二三四五六日天]|周[一二三四五六日天])\s*\d{1,2}:\d{2}"
    r"|\d{4}[年/-]\d{1,2}[月/-]\d{1,2}日?(?:\s+\d{1,2}:\d{2})?"
    r"|\d{1,2}月\d{1,2}日(?:\s+\d{1,2}:\d{2})?"
    r")$"
)

# 微信聊天区系统提示与界面噪音（严禁误作工作消息）
_SYSTEM_NOISE_SUBSTRINGS: tuple[str, ...] = (
    "查看更多消息",
    "以上是历史消息",
    "以下为新消息",
    "撤回了一条消息",
    "拍了拍",
    "开启了朋友验证",
    "你们已经成为好友",
)

_HEADER_NOISE: frozenset[str] = frozenset({"...", "···", "微信", "WeChat", "Weixin", "聊天信息"})


@dataclass
class _LineFeatures:
    """单行 OCR 框附带的视觉与几何特征。"""

    box: OcrTextBox
    x_left_ratio: float
    x_right_ratio: float
    x_center_ratio: float
    is_green_bubble: bool
    bg_rgb: tuple[float, float, float]
    bg_diff_from_canvas: float
    left_avatar_contrast: float
    right_avatar_contrast: float
    preliminary_direction: MessageDirection


def _estimate_canvas_bg(roi_rgb: np.ndarray) -> np.ndarray:
    """估算聊天区域背景底色（取左右最边缘像素的中位数，兼容浅色和深色主题）。"""
    h, w = roi_rgb.shape[:2]
    if h < 10 or w < 10:
        return np.array([245.0, 245.0, 245.0])
    strip_w = max(2, int(w * 0.02))
    samples = np.concatenate(
        [
            roi_rgb[:, :strip_w, :].reshape(-1, 3),
            roi_rgb[:, w - strip_w :, :].reshape(-1, 3),
        ],
        axis=0,
    )
    return np.median(samples.astype(np.float32), axis=0)


def _sample_bubble_bg(
    roi_rgb: np.ndarray,
    box: OcrTextBox,
    canvas_bg: np.ndarray,
) -> tuple[tuple[float, float, float], bool, float]:
    """采样文本框紧邻边缘像素估算气泡底色，检测微信绿色发出气泡与底色差异。"""
    h, w = roi_rgb.shape[:2]
    pad_x = max(3, min(10, int(box.height * 0.35)))
    pad_y = max(2, min(8, int(box.height * 0.25)))

    rx1 = max(0, box.x1 - pad_x)
    ry1 = max(0, box.y1 - pad_y)
    rx2 = min(w, box.x2 + pad_x)
    ry2 = min(h, box.y2 + pad_y)

    patch = roi_rgb[ry1:ry2, rx1:rx2]
    if patch.size == 0:
        return ((float(canvas_bg[0]), float(canvas_bg[1]), float(canvas_bg[2])), False, 0.0)

    # 优先取文本框四周 3px 边框环带（避开文字笔画，直取气泡填充底色）
    ring_pixels: list[np.ndarray] = []
    if box.y1 > ry1:
        ring_pixels.append(roi_rgb[ry1 : box.y1, rx1:rx2].reshape(-1, 3))
    if ry2 > box.y2:
        ring_pixels.append(roi_rgb[box.y2 : ry2, rx1:rx2].reshape(-1, 3))
    if box.x1 > rx1:
        ring_pixels.append(roi_rgb[ry1:ry2, rx1 : box.x1].reshape(-1, 3))
    if rx2 > box.x2:
        ring_pixels.append(roi_rgb[ry1:ry2, box.x2 : rx2].reshape(-1, 3))

    if ring_pixels:
        sample = np.concatenate(ring_pixels, axis=0).astype(np.float32)
    else:
        sample = patch.reshape(-1, 3).astype(np.float32)

    med = np.median(sample, axis=0)
    r, g, b = float(med[0]), float(med[1]), float(med[2])

    # 微信浅色发出绿气泡 (#95EC69 / #89D961) 与深色发出绿气泡 (#2B9E5A / #3EB575)
    is_green = (g - r >= 16.0) and (g - b >= 18.0) and (g >= 110.0)
    diff_canvas = float(np.linalg.norm(med - canvas_bg))
    return ((r, g, b), is_green, diff_canvas)


def _sample_avatar_contrast(
    roi_rgb: np.ndarray,
    y1: int,
    y2: int,
    canvas_bg: np.ndarray,
) -> tuple[float, float]:
    """检测该行对应的最左侧与最右侧头像带是否存在明显非背景头像块。"""
    h, w = roi_rgb.shape[:2]
    band_y1 = max(0, y1 - 8)
    band_y2 = min(h, max(y2 + 6, y1 + 36))
    if band_y2 <= band_y1 or w < 80:
        return (0.0, 0.0)

    l_x1, l_x2 = max(0, int(w * 0.01)), max(4, int(w * 0.11))
    r_x1, r_x2 = min(w - 4, int(w * 0.89)), min(w, int(w * 0.99))

    left_strip = roi_rgb[band_y1:band_y2, l_x1:l_x2].astype(np.float32)
    right_strip = roi_rgb[band_y1:band_y2, r_x1:r_x2].astype(np.float32)

    left_diff = float(np.linalg.norm(left_strip - canvas_bg, axis=2).mean()) if left_strip.size else 0.0
    right_diff = float(np.linalg.norm(right_strip - canvas_bg, axis=2).mean()) if right_strip.size else 0.0
    return (left_diff, right_diff)


def _classify_direction(
    x_left_ratio: float,
    x_right_ratio: float,
    is_green: bool,
    bg_diff_from_canvas: float,
    left_avatar: float,
    right_avatar: float,
) -> tuple[MessageDirection, str]:
    """综合位置、气泡颜色、头像布局三类线索判定方向，冲突或证据不足返回 UNKNOWN。"""
    incoming_score = 0
    outgoing_score = 0
    cues: list[str] = []

    # 1. 气泡水平位置信号
    is_left_pos = x_left_ratio <= 0.25 and x_right_ratio <= 0.86
    is_right_pos = x_right_ratio >= 0.74 and x_left_ratio >= 0.16
    if is_left_pos and not is_right_pos:
        incoming_score += 1
        cues.append("左对齐")
    elif is_right_pos and not is_left_pos:
        outgoing_score += 1
        cues.append("右对齐")

    # 2. 微信气泡颜色信号
    if is_green:
        outgoing_score += 2
        cues.append("绿气泡")
    elif bg_diff_from_canvas >= 6.0 and is_left_pos and not is_right_pos:
        incoming_score += 1
        cues.append("非绿气泡")

    # 3. 头像区域对比度信号
    if left_avatar >= 12.0 and left_avatar > right_avatar + 6.0:
        incoming_score += 1
        cues.append("左头像")
    elif right_avatar >= 12.0 and right_avatar > left_avatar + 6.0:
        outgoing_score += 1
        cues.append("右头像")

    # 冲突检测：若两侧都有显著证据或总分不足，诚实返回 UNKNOWN
    if outgoing_score >= 2 and incoming_score == 0:
        return (MessageDirection.OUTGOING, "+".join(cues))
    if incoming_score >= 2 and outgoing_score == 0:
        return (MessageDirection.INCOMING, "+".join(cues))
    if outgoing_score >= 3 and incoming_score <= 1:
        return (MessageDirection.OUTGOING, "+".join(cues))
    if incoming_score >= 3 and outgoing_score <= 1:
        return (MessageDirection.INCOMING, "+".join(cues))
    return (MessageDirection.UNKNOWN, "+".join(cues) if cues else "线索不足")


def extract_conversation_title(header_boxes: list[OcrTextBox]) -> str:
    """从微信顶部标题条 ROI 提取当前会话名（群名或联系人名）。"""
    candidates: list[str] = []
    for box in header_boxes:
        text = box.text.strip()
        if not text or text in _HEADER_NOISE:
            continue
        if len(text) <= 1:
            continue
        candidates.append(text)
    if not candidates:
        return ""
    # 取最靠左的主标题并清理尾部孤立符号
    return candidates[0].strip(" ·•")


def parse_wechat_message_roi(
    message_roi_rgb: np.ndarray,
    boxes: list[OcrTextBox],
    header_boxes: list[OcrTextBox] | None = None,
    limit: int = 30,
) -> tuple[str, list[VisibleMessage]]:
    """将微信消息区 OCR 框还原为结构化聊天消息列表（含方向、时间、发送人与多行合并）。"""
    conversation_title = extract_conversation_title(header_boxes or [])
    if not boxes or message_roi_rgb is None or message_roi_rgb.size == 0:
        return (conversation_title, [])

    roi_h, roi_w = message_roi_rgb.shape[:2]
    if roi_w <= 0 or roi_h <= 0:
        return (conversation_title, [])

    canvas_bg = _estimate_canvas_bg(message_roi_rgb)
    heights = [b.height for b in boxes if b.height > 4]
    median_h = float(np.median(heights)) if heights else 20.0

    # 第一步：分离时间条、过滤噪音，并为每行提取几何+颜色+头像特征
    timeline_items: list[tuple[str, Any]] = []  # ("time", str) | ("line", _LineFeatures)
    for box in boxes:
        text = box.text.strip()
        if not text:
            continue
        if any(noise in text for noise in _SYSTEM_NOISE_SUBSTRINGS):
            continue

        x_left_r = box.x1 / roi_w
        x_right_r = box.x2 / roi_w
        x_center_r = box.x_center / roi_w

        if _WECHAT_TIME_RE.match(text) and 0.20 <= x_center_r <= 0.80:
            timeline_items.append(("time", text))
            continue

        # 过滤处于左右极端头像区域内的误识别字符（如头像里的文字水印）
        if x_right_r <= 0.11 or x_left_r >= 0.89:
            continue

        bg_rgb, is_green, bg_diff = _sample_bubble_bg(message_roi_rgb, box, canvas_bg)
        left_av, right_av = _sample_avatar_contrast(message_roi_rgb, box.y1, box.y2, canvas_bg)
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

    # 第二步：按时间段切片，识别群聊发送人标签 + 合并同一气泡内的多行文本
    messages: list[VisibleMessage] = []
    current_timestamp: str | None = None
    pending_lines: list[_LineFeatures] = []

    def _flush_segment(lines: list[_LineFeatures], ts: str | None) -> None:
        if not lines:
            return
        idx = 0
        n = len(lines)
        while idx < n:
            cur = lines[idx]
            detected_sender: str | None = None

            # 检测群聊发送人昵称行：位于左侧气泡正上方、贴近画布底色（不在气泡内）、短文本、无句末标点
            if idx + 1 < n and _looks_like_group_sender_line(cur, lines[idx + 1], roi_w, median_h):
                detected_sender = cur.box.text.strip()
                idx += 1
                cur = lines[idx]

            # 合并同一气泡的多行
            group: list[_LineFeatures] = [cur]
            while idx + 1 < n and _should_merge_bubble_lines(
                group[-1], lines[idx + 1], roi_w, median_h
            ):
                idx += 1
                group.append(lines[idx])

            msg = _build_message_from_group(
                roi_rgb=message_roi_rgb,
                canvas_bg=canvas_bg,
                group=group,
                timestamp=ts,
                detected_sender=detected_sender,
            )
            messages.append(msg)
            idx += 1

    for kind, payload in timeline_items:
        if kind == "time":
            _flush_segment(pending_lines, current_timestamp)
            pending_lines = []
            current_timestamp = str(payload)
        else:
            pending_lines.append(payload)

    _flush_segment(pending_lines, current_timestamp)
    return (conversation_title, messages[-limit:])


def _looks_like_group_sender_line(
    top: _LineFeatures,
    below: _LineFeatures,
    roi_w: int,
    median_h: float,
) -> bool:
    """判断 top 行是否为群聊中紧邻在他人气泡上方的发送人昵称行。"""
    text = top.box.text.strip()
    if not text or len(text) > 18:
        return False
    if any(ch in text for ch in "。！？!?;；，,：:"):
        return False
    if top.is_green_bubble or below.is_green_bubble:
        return False
    if top.x_left_ratio > 0.28 or below.x_left_ratio > 0.28:
        return False
    if abs(top.box.x1 - below.box.x1) > max(28, int(roi_w * 0.08)):
        return False
    y_gap = below.box.y1 - top.box.y2
    if y_gap < -2 or y_gap > max(26, int(median_h * 1.4)):
        return False
    # 关键区分：昵称直接绘制在聊天背景上，底色与画布接近；下方消息正文在白色/气泡框内，与画布底色差异更大
    if top.bg_diff_from_canvas <= 10.0 and below.bg_diff_from_canvas >= top.bg_diff_from_canvas + 4.0:
        return True
    # 兼容白底主题下昵称字号明显偏小且紧贴在气泡上方
    if top.box.height <= below.box.height * 0.84 and top.box.width <= roi_w * 0.28:
        return True
    return False


def _should_merge_bubble_lines(
    prev: _LineFeatures,
    nxt: _LineFeatures,
    roi_w: int,
    median_h: float,
) -> bool:
    """判断相邻两行 OCR 文本是否属于同一个聊天气泡。"""
    y_gap = nxt.box.y1 - prev.box.y2
    if y_gap < -4 or y_gap > max(16, int(median_h * 1.15)):
        return False

    # 绿气泡与非绿气泡绝不合并
    if prev.is_green_bubble != nxt.is_green_bubble:
        return False

    # 如果方向明确相反，绝不合并
    if (
        prev.preliminary_direction != MessageDirection.UNKNOWN
        and nxt.preliminary_direction != MessageDirection.UNKNOWN
        and prev.preliminary_direction != nxt.preliminary_direction
    ):
        return False

    # 气泡底色差异过大说明跨越了气泡边界（如昵称->气泡 或 气泡->新气泡）
    bg_dist = float(np.linalg.norm(np.array(prev.bg_rgb) - np.array(nxt.bg_rgb)))
    if bg_dist > 26.0:
        return False

    # 检查水平对齐（左气泡看左边缘对齐，右气泡看左边缘或右边缘对齐）
    tol = max(24, int(roi_w * 0.08))
    if prev.is_green_bubble or prev.preliminary_direction == MessageDirection.OUTGOING:
        if abs(prev.box.x1 - nxt.box.x1) > tol and abs(prev.box.x2 - nxt.box.x2) > tol:
            return False
    else:
        if abs(prev.box.x1 - nxt.box.x1) > tol:
            return False

    return True


def _build_message_from_group(
    roi_rgb: np.ndarray,
    canvas_bg: np.ndarray,
    group: list[_LineFeatures],
    timestamp: str | None,
    detected_sender: str | None,
) -> VisibleMessage:
    roi_h, roi_w = roi_rgb.shape[:2]
    _ = roi_h
    x1 = min(item.box.x1 for item in group)
    y1 = min(item.box.y1 for item in group)
    x2 = max(item.box.x2 for item in group)
    y2 = max(item.box.y2 for item in group)

    x_left_r = x1 / roi_w
    x_right_r = x2 / roi_w
    any_green = any(item.is_green_bubble for item in group)
    max_bg_diff = max(item.bg_diff_from_canvas for item in group)

    # 使用整块气泡顶部的头像带判定左右头像存在性（多行消息头像固定在顶部）
    left_av, right_av = _sample_avatar_contrast(roi_rgb, y1, min(y2, y1 + 38), canvas_bg)
    direction, cue_summary = _classify_direction(
        x_left_ratio=x_left_r,
        x_right_ratio=x_right_r,
        is_green=any_green,
        bg_diff_from_canvas=max_bg_diff,
        left_avatar=left_av,
        right_avatar=right_av,
    )

    # 若检测到群聊昵称且右侧无冲突，强化为 incoming
    if detected_sender and direction == MessageDirection.UNKNOWN and not any_green:
        direction = MessageDirection.INCOMING
        cue_summary = f"群昵称+{cue_summary}"

    sender = detected_sender
    if direction == MessageDirection.OUTGOING and not sender:
        sender = "我"

    # 合并多行文本（中文间直接拼接，英文词尾补空格）
    parts: list[str] = []
    for item in group:
        seg = item.box.text.strip()
        if not seg:
            continue
        if parts and parts[-1][-1].isascii() and seg[0].isascii():
            parts.append(" " + seg)
        else:
            parts.append(seg)
    content = "".join(parts)
    avg_score = sum(item.box.score for item in group) / len(group)

    return VisibleMessage(
        content=content,
        sender=sender,
        timestamp=timestamp,
        direction=direction,
        source_control_type="OCR_Bubble",
        confidence_note=f"局部OCR({cue_summary})",
        ocr_score=round(avg_score, 3),
        bbox=(x1, y1, x2, y2),
    )
