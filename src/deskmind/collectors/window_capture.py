"""基于 Win32 PrintWindow (PW_RENDERFULLCONTENT) 的单窗口内存捕获模块。

严格隐私与安全约束：
- 仅针对用户指定的单个窗口句柄 (HWND) 执行捕获，严禁全屏截图或扫描无关窗口。
- 捕获结果仅保留为内存中的 numpy.ndarray (RGB)，绝不写入磁盘文件。
- 明确检测窗口正常、被遮挡、最小化、托盘隐藏、黑屏/空白帧状态，不隐瞒捕获失败。
"""

import ctypes
from ctypes import wintypes
import time
from typing import Any

import numpy as np
import pywintypes
import win32con
import win32gui
import win32ui

from deskmind.collectors.models import CaptureResult, CaptureStatus, WeChatRoiConfig
from deskmind.collectors.win32_utils import is_window_alive

# Win32 PrintWindow 标志：请求 DWM 合成完整客户区与 GPU 加速内容
_PW_RENDERFULLCONTENT = 0x00000002
_DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)
_DPI_INITIALIZED = False


def ensure_dpi_awareness() -> None:
    """在独立 CLI 脚本中启用 Per-Monitor DPI v2，确保 GetWindowRect 返回物理像素。"""
    global _DPI_INITIALIZED
    if _DPI_INITIALIZED:
        return
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(
            _DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        )
    except Exception:  # noqa: BLE001
        pass
    _DPI_INITIALIZED = True


def _rects_overlap(
    a: tuple[int, int, int, int], b: tuple[int, int, int, int]
) -> bool:
    inter_w = min(a[2], b[2]) - max(a[0], b[0])
    inter_h = min(a[3], b[3]) - max(a[1], b[1])
    return inter_w > 24 and inter_h > 24


def is_window_occluded(hwnd: int) -> bool:
    """检测目标窗口在 Z 序上方是否存在可见的其他顶层窗口遮挡。"""
    if not is_window_alive(hwnd):
        return False
    try:
        target_rect = win32gui.GetWindowRect(hwnd)
        prev_hwnd = win32gui.GetWindow(hwnd, win32con.GW_HWNDPREV)
        steps = 0
        while prev_hwnd and steps < 60:
            steps += 1
            if (
                win32gui.IsWindowVisible(prev_hwnd)
                and not win32gui.IsIconic(prev_hwnd)
            ):
                rect = win32gui.GetWindowRect(prev_hwnd)
                if (rect[2] - rect[0]) > 40 and (rect[3] - rect[1]) > 40:
                    if _rects_overlap(target_rect, rect):
                        return True
            prev_hwnd = win32gui.GetWindow(prev_hwnd, win32con.GW_HWNDPREV)
    except pywintypes.error:
        return False
    return False


def capture_window_printwindow(
    hwnd: int,
    check_occlusion: bool = True,
) -> CaptureResult:
    """仅对指定 HWND 执行 PrintWindow(PW_RENDERFULLCONTENT=2) 内存捕获。"""
    start = time.monotonic()
    ensure_dpi_awareness()

    if not is_window_alive(hwnd):
        return CaptureResult(
            hwnd=hwnd,
            status=CaptureStatus.INVALID_WINDOW,
            elapsed_ms=(time.monotonic() - start) * 1000.0,
            message="目标窗口句柄无效或已关闭",
        )

    try:
        is_visible = bool(win32gui.IsWindowVisible(hwnd))
        is_minimized = bool(win32gui.IsIconic(hwnd))
        rect = win32gui.GetWindowRect(hwnd)
    except pywintypes.error as exc:
        return CaptureResult(
            hwnd=hwnd,
            status=CaptureStatus.FAILED,
            elapsed_ms=(time.monotonic() - start) * 1000.0,
            message=f"读取窗口状态失败：{exc}",
        )

    width = max(0, int(rect[2] - rect[0]))
    height = max(0, int(rect[3] - rect[1]))

    if is_minimized:
        return CaptureResult(
            hwnd=hwnd,
            status=CaptureStatus.MINIMIZED,
            width=width,
            height=height,
            is_visible=is_visible,
            is_minimized=True,
            elapsed_ms=(time.monotonic() - start) * 1000.0,
            message="目标窗口已最小化，PrintWindow 无法采集最小化窗口内容，请还原窗口",
        )

    if not is_visible:
        return CaptureResult(
            hwnd=hwnd,
            status=CaptureStatus.TRAY_HIDDEN,
            width=width,
            height=height,
            is_visible=False,
            is_minimized=False,
            elapsed_ms=(time.monotonic() - start) * 1000.0,
            message="目标窗口当前隐藏（可能已收至系统托盘），请先打开主窗口",
        )

    if width < 80 or height < 80:
        return CaptureResult(
            hwnd=hwnd,
            status=CaptureStatus.FAILED,
            width=width,
            height=height,
            is_visible=True,
            elapsed_ms=(time.monotonic() - start) * 1000.0,
            message=f"目标窗口尺寸过小 ({width}x{height})，非有效聊天窗口",
        )

    occluded = is_window_occluded(hwnd) if check_occlusion else False

    hwnd_dc = 0
    mfc_dc = None
    save_dc = None
    bitmap = None
    try:
        hwnd_dc = win32gui.GetWindowDC(hwnd)
        if not hwnd_dc:
            return CaptureResult(
                hwnd=hwnd,
                status=CaptureStatus.FAILED,
                width=width,
                height=height,
                is_visible=True,
                is_occluded=occluded,
                elapsed_ms=(time.monotonic() - start) * 1000.0,
                message="GetWindowDC 返回空句柄（可能权限不足）",
            )

        mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
        save_dc = mfc_dc.CreateCompatibleDC()
        bitmap = win32ui.CreateBitmap()
        bitmap.CreateCompatibleBitmap(mfc_dc, width, height)
        save_dc.SelectObject(bitmap)

        # 调用 User32 PrintWindow(..., PW_RENDERFULLCONTENT=2)
        pw_ok = bool(
            ctypes.windll.user32.PrintWindow(
                wintypes.HWND(hwnd),
                wintypes.HDC(save_dc.GetSafeHdc()),
                wintypes.UINT(_PW_RENDERFULLCONTENT),
            )
        )
        if not pw_ok:
            return CaptureResult(
                hwnd=hwnd,
                status=CaptureStatus.FAILED,
                width=width,
                height=height,
                is_visible=True,
                is_occluded=occluded,
                elapsed_ms=(time.monotonic() - start) * 1000.0,
                message="PrintWindow(PW_RENDERFULLCONTENT=2) 返回 False，可能需要切换 WGC 单窗口捕获",
            )

        raw_bytes = bitmap.GetBitmapBits(True)
        bgra = np.frombuffer(raw_bytes, dtype=np.uint8).reshape((height, width, 4))
        # 转成独立 RGB 内存副本，释放 GDI 位图后依然安全
        rgb = bgra[:, :, [2, 1, 0]].copy()
    except Exception as exc:  # noqa: BLE001
        return CaptureResult(
            hwnd=hwnd,
            status=CaptureStatus.FAILED,
            width=width,
            height=height,
            is_visible=True,
            is_occluded=occluded,
            elapsed_ms=(time.monotonic() - start) * 1000.0,
            message=f"单窗口捕获异常：{exc}",
        )
    finally:
        if bitmap is not None:
            try:
                win32gui.DeleteObject(bitmap.GetHandle())
            except Exception:  # noqa: BLE001
                pass
        if save_dc is not None:
            try:
                save_dc.DeleteDC()
            except Exception:  # noqa: BLE001
                pass
        if mfc_dc is not None:
            try:
                mfc_dc.DeleteDC()
            except Exception:  # noqa: BLE001
                pass
        if hwnd_dc:
            try:
                win32gui.ReleaseDC(hwnd, hwnd_dc)
            except Exception:  # noqa: BLE001
                pass

    elapsed_ms = (time.monotonic() - start) * 1000.0
    gray = rgb.mean(axis=2)
    mean_val = float(gray.mean())
    std_val = float(gray.std())

    if mean_val < 2.5 and std_val < 2.0:
        return CaptureResult(
            hwnd=hwnd,
            status=CaptureStatus.BLACK_FRAME,
            width=width,
            height=height,
            is_visible=True,
            is_occluded=occluded,
            mean_brightness=mean_val,
            std_brightness=std_val,
            elapsed_ms=elapsed_ms,
            image_rgb=None,
            message="捕获结果为全黑帧（Qt/GPU 硬件加速窗口可能不支持 PrintWindow），建议切换 WGC 单窗口方案",
        )

    if std_val < 1.2:
        return CaptureResult(
            hwnd=hwnd,
            status=CaptureStatus.BLANK_FRAME,
            width=width,
            height=height,
            is_visible=True,
            is_occluded=occluded,
            mean_brightness=mean_val,
            std_brightness=std_val,
            elapsed_ms=elapsed_ms,
            image_rgb=None,
            message="捕获结果为纯色空白帧，未包含有效聊天内容",
        )

    status = CaptureStatus.OK_OCCLUDED if occluded else CaptureStatus.OK
    note = (
        f"单窗口捕获成功 ({width}x{height}，被遮挡态，{elapsed_ms:.0f}ms)"
        if occluded
        else f"单窗口捕获成功 ({width}x{height}，正常显示态，{elapsed_ms:.0f}ms)"
    )
    return CaptureResult(
        hwnd=hwnd,
        status=status,
        width=width,
        height=height,
        is_visible=True,
        is_occluded=occluded,
        mean_brightness=mean_val,
        std_brightness=std_val,
        elapsed_ms=elapsed_ms,
        image_rgb=rgb,
        message=note,
    )


def crop_normalized_roi(
    image_rgb: np.ndarray,
    ratios: tuple[float, float, float, float],
) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    """按归一化比例 (left, top, right, bottom) 裁剪内存图像并返回像素框。"""
    h, w = image_rgb.shape[:2]
    x1 = max(0, min(w - 1, int(round(ratios[0] * w))))
    y1 = max(0, min(h - 1, int(round(ratios[1] * h))))
    x2 = max(x1 + 1, min(w, int(round(ratios[2] * w))))
    y2 = max(y1 + 1, min(h, int(round(ratios[3] * h))))
    return (image_rgb[y1:y2, x1:x2], (x1, y1, x2, y2))


def compute_wechat_roi_rects(
    width: int,
    height: int,
    window_title: str,
    roi_config: WeChatRoiConfig,
) -> dict[str, Any]:
    """计算微信顶部标题条与消息区 ROI 的像素坐标，供 OCR 裁剪与可视化预览复用。"""
    mode = roi_config.resolve_mode(window_title, width)
    m_ratios = roi_config.message_ratios(mode)
    h_ratios = roi_config.header_ratios(mode)
    msg_rect = (
        int(round(m_ratios[0] * width)),
        int(round(m_ratios[1] * height)),
        int(round(m_ratios[2] * width)),
        int(round(m_ratios[3] * height)),
    )
    hdr_rect = (
        int(round(h_ratios[0] * width)),
        int(round(h_ratios[1] * height)),
        int(round(h_ratios[2] * width)),
        int(round(h_ratios[3] * height)),
    )
    return {
        "resolved_mode": mode,
        "header_rect": hdr_rect,
        "message_rect": msg_rect,
    }
