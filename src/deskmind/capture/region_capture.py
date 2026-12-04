"""多显示器、多 DPI 内存局部区域截图模块。

严格隐私与安全约束：
- 绝不截取整个桌面作为识别内容，仅按用户框选的矩形区域向对应显示器请求像素。
- 截图结果仅保存在内存（numpy.ndarray RGB），绝不写入磁盘或临时文件。
- 绝不读取或修改系统剪贴板。
- 绝不上传云端。
"""

from __future__ import annotations

from dataclasses import dataclass, field
import time
from typing import Any

import numpy as np
from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QPixmap, QScreen
from PySide6.QtWidgets import QApplication


@dataclass(frozen=True)
class ScreenGeometrySpec:
    """抽象显示器几何与 DPI 信息（便于多屏/混 DPI 纯坐标计算与单元测试）。"""

    index: int
    name: str
    x: int
    y: int
    width: int
    height: int
    dpr: float = 1.0

    @property
    def rect(self) -> QRect:
        return QRect(self.x, self.y, self.width, self.height)


@dataclass(frozen=True)
class ScreenSlice:
    """用户选区与单个显示器的交集切片（逻辑坐标与局部坐标）。"""

    screen_index: int
    screen_name: str
    # 相对于该显示器左上角的逻辑矩形（用于 QScreen.grabWindow）
    local_rect: QRect
    # 相对于整个用户选区左上角的逻辑矩形（用于跨屏拼接）
    dest_logical_rect: QRect
    dpr: float


@dataclass
class RegionCaptureResult:
    """局部区域内存截图结果（图像仅驻留内存，严禁落盘）。"""

    ok: bool
    image_rgb: np.ndarray | None = None
    logical_rect: tuple[int, int, int, int] = (0, 0, 0, 0)
    pixel_width: int = 0
    pixel_height: int = 0
    dpr: float = 1.0
    screen_names: list[str] = field(default_factory=list)
    elapsed_ms: float = 0.0
    error: str = ""


def compute_screen_slices(
    selection_rect: QRect,
    screens: list[ScreenGeometrySpec],
) -> list[ScreenSlice]:
    """计算用户框选矩形在多显示器（含负坐标与混合 DPI）上的精确局部切片。"""
    norm = selection_rect.normalized()
    if norm.width() <= 0 or norm.height() <= 0 or not screens:
        return []

    slices: list[ScreenSlice] = []
    for spec in screens:
        inter = norm.intersected(spec.rect)
        if inter.isEmpty() or inter.width() <= 0 or inter.height() <= 0:
            continue
        local_rect = QRect(
            inter.x() - spec.x,
            inter.y() - spec.y,
            inter.width(),
            inter.height(),
        )
        dest_rect = QRect(
            inter.x() - norm.x(),
            inter.y() - norm.y(),
            inter.width(),
            inter.height(),
        )
        slices.append(
            ScreenSlice(
                screen_index=spec.index,
                screen_name=spec.name,
                local_rect=local_rect,
                dest_logical_rect=dest_rect,
                dpr=max(0.5, float(spec.dpr)),
            )
        )
    return slices


def qimage_to_rgb_array(image: QImage) -> np.ndarray:
    """将 QImage 安全转换为内存连续 RGB uint8 ndarray（正确处理 4 字节行对齐）。"""
    if image.isNull():
        return np.empty((0, 0, 3), dtype=np.uint8)
    rgb_img = image.convertToFormat(QImage.Format.Format_RGB888)
    w = rgb_img.width()
    h = rgb_img.height()
    if w <= 0 or h <= 0:
        return np.empty((0, 0, 3), dtype=np.uint8)
    bpl = rgb_img.bytesPerLine()
    ptr = rgb_img.constBits()
    arr = np.frombuffer(ptr, dtype=np.uint8, count=h * bpl).reshape((h, bpl))
    return arr[:, : w * 3].reshape((h, w, 3)).copy()


def rgb_array_to_qpixmap(image_rgb: np.ndarray) -> QPixmap:
    """将内存 RGB uint8 ndarray 转为用于界面预览的 QPixmap（全程内存）。"""
    if image_rgb is None or image_rgb.size == 0 or image_rgb.ndim != 3:
        return QPixmap()
    contiguous = np.ascontiguousarray(image_rgb, dtype=np.uint8)
    h, w, ch = contiguous.shape
    if ch != 3 or w <= 0 or h <= 0:
        return QPixmap()
    qimg = QImage(
        contiguous.data,
        w,
        h,
        w * 3,
        QImage.Format.Format_RGB888,
    )
    # copy() 脱离 numpy 缓冲区生命周期，确保渲染安全
    return QPixmap.fromImage(qimg.copy())


def _specs_from_qt_screens(qt_screens: list[QScreen]) -> list[ScreenGeometrySpec]:
    specs: list[ScreenGeometrySpec] = []
    for idx, scr in enumerate(qt_screens):
        g = scr.geometry()
        specs.append(
            ScreenGeometrySpec(
                index=idx,
                name=scr.name() or f"DISPLAY{idx + 1}",
                x=g.x(),
                y=g.y(),
                width=g.width(),
                height=g.height(),
                dpr=float(scr.devicePixelRatio() or 1.0),
            )
        )
    return specs


def capture_region_in_memory(
    global_rect: QRect,
    qt_screens: list[QScreen] | None = None,
) -> RegionCaptureResult:
    """仅抓取用户选中的全局逻辑矩形区域到内存 RGB 数组，支持多显示器与混合 DPI。"""
    start = time.monotonic()
    norm = global_rect.normalized()
    if norm.width() < 2 or norm.height() < 2:
        return RegionCaptureResult(
            ok=False,
            logical_rect=(norm.x(), norm.y(), norm.width(), norm.height()),
            elapsed_ms=(time.monotonic() - start) * 1000.0,
            error="选区尺寸过小，无法截图",
        )

    screens = qt_screens if qt_screens is not None else list(QApplication.screens())
    if not screens:
        return RegionCaptureResult(
            ok=False,
            logical_rect=(norm.x(), norm.y(), norm.width(), norm.height()),
            elapsed_ms=(time.monotonic() - start) * 1000.0,
            error="未检测到可用显示器",
        )

    specs = _specs_from_qt_screens(screens)
    slices = compute_screen_slices(norm, specs)
    if not slices:
        return RegionCaptureResult(
            ok=False,
            logical_rect=(norm.x(), norm.y(), norm.width(), norm.height()),
            elapsed_ms=(time.monotonic() - start) * 1000.0,
            error="选区未落在任何可用显示器范围内",
        )

    try:
        if len(slices) == 1:
            sl = slices[0]
            scr = screens[sl.screen_index]
            # 仅请求该显示器上选中的局部矩形区域，严禁抓全屏
            pixmap = scr.grabWindow(
                0,
                sl.local_rect.x(),
                sl.local_rect.y(),
                sl.local_rect.width(),
                sl.local_rect.height(),
            )
            if pixmap.isNull():
                return RegionCaptureResult(
                    ok=False,
                    logical_rect=(norm.x(), norm.y(), norm.width(), norm.height()),
                    elapsed_ms=(time.monotonic() - start) * 1000.0,
                    error="系统返回空白局部截图，请重试",
                )
            rgb = qimage_to_rgb_array(pixmap.toImage())
            return RegionCaptureResult(
                ok=rgb.size > 0,
                image_rgb=rgb,
                logical_rect=(norm.x(), norm.y(), norm.width(), norm.height()),
                pixel_width=int(rgb.shape[1]) if rgb.size > 0 else 0,
                pixel_height=int(rgb.shape[0]) if rgb.size > 0 else 0,
                dpr=sl.dpr,
                screen_names=[sl.screen_name],
                elapsed_ms=(time.monotonic() - start) * 1000.0,
                error="" if rgb.size > 0 else "局部截图像素数据为空",
            )

        # 跨多个显示器（可能包含不同 DPI）：仅抓取各屏交集区域，按最高 DPR 在内存中拼接
        target_dpr = max(sl.dpr for sl in slices)
        canvas_w = max(1, int(round(norm.width() * target_dpr)))
        canvas_h = max(1, int(round(norm.height() * target_dpr)))
        canvas = QImage(canvas_w, canvas_h, QImage.Format.Format_RGB888)
        canvas.fill(Qt.GlobalColor.black)

        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        captured_names: list[str] = []
        try:
            for sl in slices:
                scr = screens[sl.screen_index]
                pix = scr.grabWindow(
                    0,
                    sl.local_rect.x(),
                    sl.local_rect.y(),
                    sl.local_rect.width(),
                    sl.local_rect.height(),
                )
                if pix.isNull():
                    continue
                captured_names.append(sl.screen_name)
                dest_f = QRectF(
                    sl.dest_logical_rect.x() * target_dpr,
                    sl.dest_logical_rect.y() * target_dpr,
                    sl.dest_logical_rect.width() * target_dpr,
                    sl.dest_logical_rect.height() * target_dpr,
                )
                src_f = QRectF(0.0, 0.0, float(pix.width()), float(pix.height()))
                painter.drawPixmap(dest_f, pix, src_f)
        finally:
            painter.end()

        rgb = qimage_to_rgb_array(canvas)
        return RegionCaptureResult(
            ok=rgb.size > 0 and len(captured_names) > 0,
            image_rgb=rgb,
            logical_rect=(norm.x(), norm.y(), norm.width(), norm.height()),
            pixel_width=int(rgb.shape[1]) if rgb.size > 0 else 0,
            pixel_height=int(rgb.shape[0]) if rgb.size > 0 else 0,
            dpr=target_dpr,
            screen_names=captured_names,
            elapsed_ms=(time.monotonic() - start) * 1000.0,
            error="" if captured_names else "跨屏局部截图失败",
        )
    except Exception as exc:  # noqa: BLE001
        return RegionCaptureResult(
            ok=False,
            logical_rect=(norm.x(), norm.y(), norm.width(), norm.height()),
            elapsed_ms=(time.monotonic() - start) * 1000.0,
            error=f"内存截图异常：{exc}",
        )
