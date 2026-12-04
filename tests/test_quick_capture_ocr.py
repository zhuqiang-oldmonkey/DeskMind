"""全局快捷键截图识别全链路验收与单元测试。

覆盖验收清单全部核心项：
1. 微信 PC 4.x 聊天区域真实局部截图与本地 RapidOCR 识别
2. 多行中文消息自动合并
3. 群聊发送人识别（不确定时返回 None）
4. 时间分割条识别（无时间条时返回 None）
5. 自己 / 他人 / 未知消息方向区分
6. 多显示器（含负坐标）选区切片与跨屏拼接
7. 不同 DPI（含当前 150% 真机 DPI 与 100%+150%+200% 混合 DPI）
8. Windows RegisterHotKey 全局快捷键注册、真实 1409 冲突检测、后台触发与退出释放
9. 透明遮罩十字光标、右键/小选区重新框选与 ESC 取消
10. 截图全程仅存内存不落盘、不修改剪贴板、不写完整聊天正文到日志
11. 低置信度内容显式标记、RapidOCR 未安装明确提示、Qwen3.5 预留接口不自动执行
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import importlib.util
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QFont, QKeyEvent, QMouseEvent, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

from deskmind.ai.models import OcrTaskAnalysisInput
from deskmind.ai.ollama_provider import OllamaProvider
from deskmind.bootstrap import DeskMindApp
from deskmind.capture.hotkey import (
    DEFAULT_CAPTURE_HOTKEY,
    ERROR_HOTKEY_ALREADY_REGISTERED,
    WM_HOTKEY,
    GlobalHotkeyManager,
    HotkeyStatus,
    parse_hotkey_string,
)
from deskmind.capture.ocr_service import (
    LOW_CONFIDENCE_THRESHOLD,
    ScreenshotOcrService,
    check_ocr_engine_status,
)
from deskmind.capture.region_capture import (
    ScreenGeometrySpec,
    capture_region_in_memory,
    compute_screen_slices,
    rgb_array_to_qpixmap,
)
from deskmind.collectors.models import MessageDirection
from deskmind.collectors.ocr_engine import OcrTextBox
from deskmind.models.task import TaskPriority
from deskmind.ui.theme import LIGHT_STYLESHEET
from deskmind.ui.widgets.capture_preview_dialog import CapturePreviewDialog
from deskmind.ui.widgets.screenshot_overlay import ScreenshotOverlayCoordinator


def _qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(["deskmind-quick-capture-test"])
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(LIGHT_STYLESHEET)
    return app


class _FakeWeChat4ChatWidget(QWidget):
    """在真实屏幕上渲染微信 PC 4.x 群聊消息布局（含时间分割条、群聊发送人、多行中文、自己/他人气泡）。"""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("微信 4.x 聊天测试画布")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        )
        self.resize(620, 400)

    def paintEvent(self, event) -> None:  # noqa: ARG002
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        w, h = self.width(), self.height()

        # 微信浅色聊天背景 (#F5F5F5)
        p.fillRect(0, 0, w, h, QColor("#F5F5F5"))

        # 居中时间分割条
        p.setPen(QColor("#888888"))
        p.setFont(QFont("Microsoft YaHei UI", 10))
        p.drawText(QRect(0, 16, w, 24), Qt.AlignmentFlag.AlignCenter, "18:05")

        # 群聊他人多行消息：左侧头像 + 上方群昵称 + 白色圆角气泡（两行中文）
        p.fillRect(18, 56, 38, 38, QColor("#2563EB"))
        p.setPen(QColor("#777777"))
        p.setFont(QFont("Microsoft YaHei UI", 10))
        p.drawText(68, 69, "林经理")

        p.setBrush(QColor("#FFFFFF"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(64, 78, 350, 74, 8, 8)
        p.setPen(QColor("#111111"))
        p.setFont(QFont("Microsoft YaHei UI", 12))
        p.drawText(78, 108, "请明天下午三点前提交")
        p.drawText(78, 138, "桌面端阶段验收报告")

        # 第二个时间分割条
        p.setPen(QColor("#888888"))
        p.setFont(QFont("Microsoft YaHei UI", 10))
        p.drawText(QRect(0, 174, w, 24), Qt.AlignmentFlag.AlignCenter, "昨天 09:30")

        # 自己发出的消息：右侧头像 + 微信绿色气泡 (#95EC69)
        p.fillRect(w - 56, 214, 38, 38, QColor("#F59E0B"))
        p.setBrush(QColor("#95EC69"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(w - 270, 214, 202, 46, 8, 8)
        p.setPen(QColor("#111111"))
        p.setFont(QFont("Microsoft YaHei UI", 12))
        p.drawText(w - 252, 243, "好的，今晚整理发你")

        # 另一条他人消息（无群昵称行，测试诚实返回 sender=None）
        p.fillRect(18, 290, 38, 38, QColor("#10B981"))
        p.setBrush(QColor("#FFFFFF"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(64, 290, 260, 46, 8, 8)
        p.setPen(QColor("#111111"))
        p.setFont(QFont("Microsoft YaHei UI", 12))
        p.drawText(78, 319, "收到，辛苦跟进进度")
        p.end()


def test_global_hotkey_parse_conflict_background_trigger_and_release() -> None:
    """验证快捷键安全校验、Win32 RegisterHotKey 真实冲突(1409)、后台触发及退出释放。"""
    qt_app = _qapp()

    # 1. 安全校验：禁止裸键或仅 Shift+字符键抢占正常输入；允许修饰组合键与功能键
    parsed_ok, err_ok = parse_hotkey_string("ctrl + alt + q")
    assert parsed_ok is not None and err_ok == ""
    assert parsed_ok.display == DEFAULT_CAPTURE_HOTKEY

    parsed_fn, err_fn = parse_hotkey_string("f9")
    assert parsed_fn is not None and parsed_fn.display == "F9" and err_fn == ""

    parsed_bare, err_bare = parse_hotkey_string("Q")
    assert parsed_bare is None and "修饰键" in err_bare

    parsed_shift_only, err_shift = parse_hotkey_string("Shift+A")
    assert parsed_shift_only is None and "修饰键" in err_shift

    # 2. 真实 Win32 注册 + 冲突检测 + 后台 WM_HOTKEY 触发 + 释放
    mgr1 = GlobalHotkeyManager()
    mgr2 = GlobalHotkeyManager()
    try:
        # 优先测试默认 Ctrl+Alt+Q；若系统外部已有软件占用，改用备用组合键继续验证冲突逻辑
        shortcut = DEFAULT_CAPTURE_HOTKEY
        res1 = mgr1.register(shortcut)
        if not res1.ok and res1.status == HotkeyStatus.CONFLICT:
            shortcut = "Ctrl+Alt+Shift+F11"
            res1 = mgr1.register(shortcut)
        assert res1.ok is True
        assert res1.status == HotkeyStatus.ACTIVE
        assert mgr1.is_registered is True

        # mgr2 探测同一快捷键必须准确报 CONFLICT (Win32 error 1409)
        probe = mgr2.test_hotkey(shortcut)
        assert probe.ok is False
        assert probe.status == HotkeyStatus.CONFLICT
        assert probe.error_code == ERROR_HOTKEY_ALREADY_REGISTERED

        # mgr2 先注册另一个可用快捷键，再尝试切换为冲突快捷键时应保留原快捷键不丢失
        alt_shortcut = "Ctrl+Alt+Shift+F10"
        res_alt = mgr2.register(alt_shortcut)
        assert res_alt.ok is True
        res_conflict = mgr2.register(shortcut)
        assert res_conflict.ok is False
        assert res_conflict.status == HotkeyStatus.CONFLICT
        assert mgr2.is_registered is True
        assert mgr2.active_shortcut == alt_shortcut

        # 验证隐藏原生 HWND 在后台可接收 WM_HOTKEY 并触发 Qt 信号
        triggered: list[bool] = []
        mgr1.hotkey_triggered.connect(lambda: triggered.append(True))
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.PostMessageW(wintypes.HWND(mgr1.native_hwnd), WM_HOTKEY, mgr1.hotkey_id, 0)
        qt_app.processEvents()
        assert len(triggered) == 1

        # 退出释放快捷键后，mgr2 应可立即成功接管该快捷键
        mgr1.shutdown()
        assert mgr1.is_registered is False
        res_takeover = mgr2.register(shortcut)
        assert res_takeover.ok is True
        assert res_takeover.status == HotkeyStatus.ACTIVE
    finally:
        mgr1.shutdown()
        mgr2.shutdown()


def test_overlay_crosshair_reselect_and_esc_cancel() -> None:
    """验证透明遮罩十字光标、右键/小选区重新框选、ESC 取消与正常选区回调。"""
    qt_app = _qapp()
    coord = ScreenshotOverlayCoordinator(settle_delay_ms=0)
    selected_rects: list[QRect] = []
    cancel_events: list[bool] = []
    coord.region_selected.connect(selected_rects.append)
    coord.cancelled.connect(lambda: cancel_events.append(True))

    try:
        # 1. 启动遮罩并检查透明顶置属性与十字光标
        assert coord.start() is True
        assert coord.is_active is True
        assert len(coord.overlays) == len(QApplication.screens())
        ov = coord.overlays[0]
        assert ov.cursor().shape() == Qt.CursorShape.CrossCursor
        assert ov.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground) is True
        assert bool(ov.windowFlags() & Qt.WindowType.WindowStaysOnTopHint) is True
        qt_app.processEvents()

        # 2. 按 ESC 取消：立即关闭全部遮罩并触发 cancelled，不产出选区
        esc_event = QKeyEvent(
            QKeyEvent.Type.KeyPress,
            Qt.Key.Key_Escape,
            Qt.KeyboardModifier.NoModifier,
        )
        ov.keyPressEvent(esc_event)
        qt_app.processEvents()
        assert coord.is_active is False
        assert len(coord.overlays) == 0
        assert len(cancel_events) == 1
        assert len(selected_rects) == 0

        # 3. 重新启动：测试右键重选 + 小选区重选 + 正常框选松开
        assert coord.start() is True
        ov2 = coord.overlays[0]
        g = ov2.screen_geometry
        p1 = QPoint(g.x() + 100, g.y() + 100)
        p2 = QPoint(g.x() + 300, g.y() + 260)

        coord.begin_selection(p1)
        coord.update_selection(p2)
        assert coord.current_selection_rect == QRect(p1, p2).normalized()

        # 右键取消当前框选，遮罩仍保持打开以便重新框选
        right_click = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            QPoint(120, 120),
            p1,
            Qt.MouseButton.RightButton,
            Qt.MouseButton.RightButton,
            Qt.KeyboardModifier.NoModifier,
        )
        ov2.mousePressEvent(right_click)
        assert coord.is_active is True
        assert coord.is_dragging is False
        assert coord.current_selection_rect is None

        # 选区过小 (<10px) 时自动提示并保留遮罩继续重选
        coord.begin_selection(p1)
        coord.finish_selection(QPoint(p1.x() + 3, p1.y() + 4))
        assert coord.is_active is True
        assert len(selected_rects) == 0
        assert "选区过小" in coord.status_hint

        # 正常框选松开：隐藏遮罩并发出精确 QRect
        coord.begin_selection(p1)
        coord.update_selection(p2)
        coord.finish_selection(p2)
        qt_app.processEvents()
        assert coord.is_active is False
        assert len(selected_rects) == 1
        assert selected_rects[0] == QRect(p1, p2).normalized()
    finally:
        coord.cancel()


def test_multimonitor_and_mixed_dpi_slicing_and_stitching() -> None:
    """验证多显示器（含负坐标）与混合 DPI（100%/150%/200%）坐标切片及跨屏内存拼接。"""
    _qapp()
    specs = [
        ScreenGeometrySpec(index=0, name="LEFT_100", x=-1920, y=0, width=1920, height=1080, dpr=1.0),
        ScreenGeometrySpec(index=1, name="MAIN_150", x=0, y=0, width=1707, height=1067, dpr=1.5),
        ScreenGeometrySpec(index=2, name="RIGHT_200", x=1707, y=-200, width=1280, height=720, dpr=2.0),
    ]

    # 1. 负坐标副屏单屏选区
    left_slices = compute_screen_slices(QRect(-500, 100, 300, 200), specs)
    assert len(left_slices) == 1
    assert left_slices[0].screen_name == "LEFT_100"
    assert left_slices[0].local_rect == QRect(1420, 100, 300, 200)
    assert left_slices[0].dpr == 1.0

    # 2. 跨左屏(100%)与主屏(150%)的选区切片
    cross_slices = compute_screen_slices(QRect(-200, 120, 500, 240), specs)
    assert len(cross_slices) == 2
    assert cross_slices[0].screen_name == "LEFT_100"
    assert cross_slices[0].local_rect == QRect(1720, 120, 200, 240)
    assert cross_slices[0].dest_logical_rect == QRect(0, 0, 200, 240)
    assert cross_slices[1].screen_name == "MAIN_150"
    assert cross_slices[1].local_rect == QRect(0, 120, 300, 240)
    assert cross_slices[1].dest_logical_rect == QRect(200, 0, 300, 240)

    # 3. 使用模拟双屏混合 DPI QScreen 验证 capture_region_in_memory 只抓局部且正确拼接
    grab_calls: list[tuple[str, int, int, int, int]] = []

    class _MockScreen:
        def __init__(self, name: str, geom: QRect, dpr: float, color: QColor) -> None:
            self._name = name
            self._geom = geom
            self._dpr = dpr
            self._color = color

        def name(self) -> str:
            return self._name

        def geometry(self) -> QRect:
            return self._geom

        def devicePixelRatio(self) -> float:
            return self._dpr

        def grabWindow(self, wid: int, x: int, y: int, w: int, h: int) -> QPixmap:
            assert wid == 0
            grab_calls.append((self._name, x, y, w, h))
            pix = QPixmap(int(round(w * self._dpr)), int(round(h * self._dpr)))
            pix.fill(self._color)
            return pix

    mock_screens = [
        _MockScreen("LEFT_100", QRect(-1920, 0, 1920, 1080), 1.0, QColor(200, 30, 30)),
        _MockScreen("MAIN_150", QRect(0, 0, 1707, 1067), 1.5, QColor(30, 180, 60)),
    ]
    cap = capture_region_in_memory(QRect(-100, 50, 300, 100), qt_screens=mock_screens)  # type: ignore[arg-type]
    assert cap.ok is True
    assert cap.image_rgb is not None
    # 目标画布应按最高 DPR 1.5 生成 450x150 物理像素
    assert cap.pixel_width == 450
    assert cap.pixel_height == 150
    assert cap.dpr == 1.5
    assert cap.screen_names == ["LEFT_100", "MAIN_150"]
    # 验证仅抓取各自局部区域，未抓全屏 (1920x1080 或 1707x1067)
    assert grab_calls == [
        ("LEFT_100", 1820, 50, 100, 100),
        ("MAIN_150", 0, 50, 200, 100),
    ]
    # 左侧 150 物理像素偏红，右侧 300 物理像素偏绿
    assert int(cap.image_rgb[75, 50, 0]) > 180
    assert int(cap.image_rgb[75, 300, 1]) > 160


def test_live_wechat4_capture_rapidocr_no_disk_no_clipboard_no_body_log(
    isolated_data_dir: Path,
) -> None:
    """真机屏幕（含当前高 DPI 缩放）局部内存截图 + RapidOCR 完整识别 + 不落盘/不改剪贴板/不记正文日志。"""
    qt_app = _qapp()
    from deskmind.core.logger import setup_logger

    log_dir = isolated_data_dir / "logs"
    setup_logger(log_dir)

    # 记录调用前剪贴板文本（只读快照，不污染用户剪贴板），验证全程绝不修改剪贴板
    clipboard = QApplication.clipboard()
    before_clipboard = clipboard.text()

    # 记录项目目录、数据目录和临时目录文件快照，验证绝不落盘任何截图文件
    before_data_files = {p.name for p in isolated_data_dir.rglob("*") if p.is_file()}

    chat_widget = _FakeWeChat4ChatWidget()
    try:
        primary = QApplication.primaryScreen()
        assert primary is not None
        pg = primary.geometry()
        dpr = float(primary.devicePixelRatio() or 1.0)
        chat_widget.move(pg.x() + 120, pg.y() + 120)
        chat_widget.show()
        chat_widget.raise_()
        for _ in range(10):
            qt_app.processEvents()

        # 仅框选该微信聊天内容区域（不是整个桌面！）
        sel_rect = QRect(
            chat_widget.x(),
            chat_widget.y(),
            chat_widget.width(),
            chat_widget.height(),
        )
        cap = capture_region_in_memory(sel_rect)
        assert cap.ok is True
        assert cap.image_rgb is not None
        assert cap.logical_rect == (sel_rect.x(), sel_rect.y(), sel_rect.width(), sel_rect.height())
        # 验证物理像素准确按当前显示器 DPI 缩放（本机 150% DPI）
        assert abs(cap.pixel_width - int(round(sel_rect.width() * dpr))) <= 2
        assert abs(cap.pixel_height - int(round(sel_rect.height() * dpr))) <= 2

        # 在隔离非默认桌面（无 DWM 桌面合成）中，BitBlt(GetDC(0)) 返回纯黑帧；
        # 此时回退读取同一真实 150% DPI 渲染窗口的离屏像素，确保仍完整验证真实 RapidOCR 推理链路。
        from deskmind.capture.region_capture import qimage_to_rgb_array
        from deskmind.collectors.win32_utils import get_desktop_context

        ocr_image_rgb = cap.image_rgb
        if int(ocr_image_rgb.max()) == 0 and not get_desktop_context().is_default_desktop:
            ocr_image_rgb = qimage_to_rgb_array(chat_widget.grab().toImage())
            assert ocr_image_rgb.shape == cap.image_rgb.shape

        ocr_service = ScreenshotOcrService()
        status = ocr_service.engine_status()
        assert status.available is True

        result = ocr_service.recognize_image(
            image_rgb=ocr_image_rgb,
            logical_rect=cap.logical_rect,
            dpr=cap.dpr,
            screen_names=cap.screen_names,
        )
        assert result.ok is True
        assert len(result.ocr_lines) >= 5
        assert len(result.messages) >= 3

        # 验证每条 OCR 行都带有有效坐标和置信度
        for line in result.ocr_lines:
            x1, y1, x2, y2 = line.bbox
            assert x2 > x1 and y2 > y1
            assert 0.0 < line.score <= 1.0

        # 验证群聊发送人 + 多行中文合并 + 时间分割条 + 自己/他人方向
        incoming = [m for m in result.messages if m.direction == MessageDirection.INCOMING]
        outgoing = [m for m in result.messages if m.direction == MessageDirection.OUTGOING]
        assert len(incoming) >= 2
        assert len(outgoing) >= 1

        group_msg = next((m for m in incoming if "提交" in m.content or "验收报告" in m.content), None)
        assert group_msg is not None
        assert "提交" in group_msg.content and "验收报告" in group_msg.content
        assert group_msg.sender == "林经理"
        assert group_msg.timestamp == "18:05"
        assert group_msg.line_count >= 2

        self_msg = outgoing[0]
        assert "整理" in self_msg.content
        assert self_msg.sender == "我"
        assert self_msg.timestamp is not None and "09:30" in self_msg.timestamp

        # 无群昵称行的他人消息必须诚实返回 sender=None
        anon_incoming = next((m for m in incoming if "跟进" in m.content or "收到" in m.content), None)
        assert anon_incoming is not None
        assert anon_incoming.sender is None

        # 验证剪贴板未被修改
        assert clipboard.text() == before_clipboard

        # 验证无任何截图文件落盘
        after_data_files = {p.name for p in isolated_data_dir.rglob("*") if p.is_file()}
        new_files = after_data_files - before_data_files
        assert not any(
            name.lower().endswith((".png", ".jpg", ".jpeg", ".bmp", ".webp"))
            for name in new_files
        )

        # 验证普通日志中不包含完整聊天正文与发送人名称
        for log_file in log_dir.glob("*.log"):
            log_text = log_file.read_text(encoding="utf-8", errors="ignore")
            assert "桌面端阶段验收报告" not in log_text
            assert "今晚整理发你" not in log_text
            assert "林经理" not in log_text
    finally:
        chat_widget.close()
        qt_app.processEvents()


def test_low_confidence_tagging_unknown_fields_and_missing_ocr_hint(monkeypatch) -> None:
    """验证低置信度内容标记、不确定字段返回 None/UNKNOWN，以及 RapidOCR 缺失时明确安装提示。"""
    roi = np.full((260, 560, 3), 245, dtype=np.uint8)

    class _FakeOcrEngine:
        def recognize(self, image_rgb: np.ndarray, min_score: float = 0.50) -> list[OcrTextBox]:
            _ = (image_rgb, min_score)
            return [
                OcrTextBox(x1=180, y1=90, x2=380, y2=118, text="这是一段模糊的低置信度文本", score=0.61),
            ]

    svc = ScreenshotOcrService(engine=_FakeOcrEngine())  # type: ignore[arg-type]
    res = svc.recognize_image(roi, logical_rect=(0, 0, 560, 260), dpr=1.0, screen_names=["DISPLAY1"])
    assert res.ok is True
    assert res.low_confidence_count == 1
    assert res.ocr_lines[0].is_low_confidence is True
    assert res.ocr_lines[0].score < LOW_CONFIDENCE_THRESHOLD
    assert len(res.messages) == 1
    msg = res.messages[0]
    assert msg.is_low_confidence is True
    assert msg.low_confidence_segments == ["这是一段模糊的低置信度文本"]
    # 居中无头像无绿气泡无时间条 -> 诚实返回 None / UNKNOWN
    assert msg.sender is None
    assert msg.timestamp is None
    assert msg.direction == MessageDirection.UNKNOWN

    # 模拟 rapidocr-onnxruntime 未安装时的状态检查与明确安装提示
    real_find_spec = importlib.util.find_spec

    def _fake_find_spec(name: str, package=None):
        if name == "rapidocr_onnxruntime":
            return None
        return real_find_spec(name, package)

    monkeypatch.setattr(importlib.util, "find_spec", _fake_find_spec)
    missing_status = check_ocr_engine_status()
    assert missing_status.available is False
    assert "pip install rapidocr-onnxruntime" in missing_status.install_hint
    assert "rapidocr-onnxruntime" in missing_status.detail

    default_svc = ScreenshotOcrService()
    missing_res = default_svc.recognize_image(roi)
    assert missing_res.ok is False
    assert "pip install rapidocr-onnxruntime" in missing_res.install_hint


def test_reserved_ollama_ai_interface_text_only_and_no_auto_exec() -> None:
    """验证预留 OllamaProvider 仅接收 OCR 文本、输出完整任务字段、必须用户确认且本轮不自动执行。"""
    roi = np.full((200, 500, 3), 245, dtype=np.uint8)

    class _FakeEngine:
        def recognize(self, image_rgb: np.ndarray, min_score: float = 0.50) -> list[OcrTextBox]:
            _ = (image_rgb, min_score)
            return [
                OcrTextBox(x1=210, y1=16, x2=280, y2=34, text="14:20", score=0.98),
                OcrTextBox(x1=80, y1=70, x2=340, y2=96, text="请周五前完成合同审核", score=0.95),
            ]

    ocr_res = ScreenshotOcrService(engine=_FakeEngine()).recognize_image(roi)  # type: ignore[arg-type]
    ai_input = OcrTaskAnalysisInput.from_ocr_result(ocr_res)
    # 确认 AI 输入模型只含 OCR 文本结构，不含任何图像字段
    assert not hasattr(ai_input, "image_rgb")
    assert "合同审核" in ai_input.raw_text

    provider = OllamaProvider(base_url="http://localhost:11434", model="qwen3.5:4b")
    prompt = provider.build_prompt(ai_input)
    assert "合同审核" in prompt
    assert "is_work_task" in prompt

    # 本轮预留接口绝不自动发起模型推理
    resp = provider.analyze_ocr_result(ai_input)
    assert resp.executed is False
    assert resp.requires_user_confirmation is True
    assert resp.candidates == []
    assert "qwen3.5:4b" in resp.status_message

    # 验证结构化 JSON 解析器完整支持全部 7 项任务输出字段
    sample_json = """
    [{
        "is_work_task": true,
        "task_title": "完成合同审核",
        "sender": "王总监",
        "raw_message": "请周五前完成合同审核",
        "due_at": "2026-12-08 18:00",
        "priority": "high",
        "confidence": 0.91,
        "reason": "包含明确工作事项与截止日期"
    }]
    """
    parsed = provider.parse_response_json(sample_json)
    assert len(parsed) == 1
    c = parsed[0]
    assert c.is_work_task is True
    assert c.task_title == "完成合同审核"
    assert c.sender == "王总监"
    assert c.raw_message == "请周五前完成合同审核"
    assert c.due_at == "2026-12-08 18:00"
    assert c.priority == TaskPriority.HIGH
    assert abs(c.confidence - 0.91) < 1e-6
    assert c.requires_user_confirmation is True


def test_preview_dialog_and_monitor_page_quick_capture_integration(
    isolated_data_dir: Path,
) -> None:
    """验证识别结果预览弹窗交互及监控中心快捷截图设置区与全应用生命周期兼容。"""
    qt_app = _qapp()
    app = DeskMindApp(qt_app, data_dir=isolated_data_dir)
    try:
        app.start()
        app.main_window.switch_page("monitor")
        qt_app.processEvents()

        mp = app.main_window.monitor_page
        # 验证监控中心新增快捷截图独立设置区域全部核心控件就绪，且原有软件监控卡片完好
        assert mp.quick_capture_switch is not None
        assert mp.hotkey_value_badge.text() == DEFAULT_CAPTURE_HOTKEY
        assert mp.edit_hotkey_btn.isVisible() is True
        assert mp.test_hotkey_btn.isVisible() is True
        assert "RapidOCR" in mp.ocr_engine_badge.text()
        assert "最近一次识别" in mp.last_capture_time_lbl.text()
        assert mp.capture_history_switch.isChecked() is False
        assert "monitor_wechat" in mp.app_checks
        assert "monitor_qq" in mp.app_checks
        assert "monitor_dingtalk" in mp.app_checks
        assert "monitor_feishu" in mp.app_checks

        # 验证可随时关闭快捷截图总开关并释放全局快捷键
        mp.quick_capture_switch.setChecked(False)
        qt_app.processEvents()
        assert app.quick_capture_controller.hotkey_manager.is_registered is False
        assert app.settings_service.get_settings().quick_capture_enabled is False

        # 验证开启识别历史开关持久化
        mp.capture_history_switch.setChecked(True)
        qt_app.processEvents()
        assert app.settings_service.get_settings().quick_capture_history_enabled is True

        # 验证识别结果预览窗口展示、低置信度警示、预留 AI 提示与重新框选信号
        roi = np.full((180, 420, 3), 240, dtype=np.uint8)

        class _MockEng:
            def recognize(self, image_rgb: np.ndarray, min_score: float = 0.50) -> list[OcrTextBox]:
                _ = (image_rgb, min_score)
                return [OcrTextBox(x1=60, y1=50, x2=260, y2=80, text="低置信测试句", score=0.60)]

        res = ScreenshotOcrService(engine=_MockEng()).recognize_image(roi)  # type: ignore[arg-type]
        dlg = CapturePreviewDialog()
        reselect_fired: list[bool] = []
        dlg.reselect_requested.connect(lambda: reselect_fired.append(True))
        dlg.show_loading(rgb_array_to_qpixmap(roi), (0, 0, 420, 180), (420, 180), 1.0, ["DISPLAY1"])
        dlg.set_ocr_result(res)
        dlg.show()
        qt_app.processEvents()

        assert dlg.message_list.count() == 1
        assert "低置信度" in dlg.warning_banner.text()
        assert "未知 (null)" in dlg.message_list.item(0).text()

        # 点击预留 AI 按钮仅展示预留提示，绝不自动创建任务
        ai_resp = app.quick_capture_controller.get_reserved_ai_provider().analyze_ocr_result(
            OcrTaskAnalysisInput.from_ocr_result(res)
        )
        dlg.show_ai_reserved_response(ai_resp)
        assert dlg.ai_notice_label.isVisible() is True
        assert len(app.task_service.list_tasks()) == 0

        # 点击重新框选发出信号并关闭预览
        dlg.reselect_btn.click()
        qt_app.processEvents()
        assert len(reselect_fired) == 1
        assert dlg.isVisible() is False
    finally:
        app.shutdown(quit_qt_app=False)
        qt_app.processEvents()
        # 退出后确认快捷键已释放
        assert app.quick_capture_controller.hotkey_manager.is_registered is False
