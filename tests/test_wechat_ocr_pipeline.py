"""微信 PC 4.x 单窗口 PrintWindow 捕获、动态 ROI、RapidOCR 版面解析与增量去重测试。

注意：本测试验证 OCR 流水线、方向判定与增量去重逻辑；不能替代真实微信 4.x 客户端真机验收。
"""

import numpy as np
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from deskmind.collectors.dedup import FrameChangeDetector, IncrementalMessageTracker
from deskmind.collectors.models import (
    CaptureStatus,
    MessageDirection,
    VisibleMessage,
    WeChatRoiConfig,
)
from deskmind.collectors.ocr_engine import OcrTextBox, get_local_ocr_engine
from deskmind.collectors.wechat_ocr_parser import parse_wechat_message_roi
from deskmind.collectors.window_capture import (
    capture_window_printwindow,
    crop_normalized_roi,
)


def _qapp() -> QApplication:
    return QApplication.instance() or QApplication(["deskmind-wechat-ocr-test"])


class _MockWeChat4Window(QWidget):
    """使用 QPainter 模拟微信 PC 4.x 三栏窗口视觉布局，用于验证 PrintWindow + OCR 流水线。"""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("微信")
        # 真实微信 PC 4.x 为无边框自绘标题栏窗口，保持几何比例一致
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.resize(960, 640)

    def paintEvent(self, event) -> None:  # noqa: ARG002
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        w, h = self.width(), self.height()

        # 1. 最左侧导航栏 (0% ~ 7%)
        p.fillRect(0, 0, int(w * 0.07), h, QColor("#2E2E2E"))

        # 2. 左侧会话列表区 (7% ~ 33%) —— ROI 必须剔除，绝不能被读为聊天消息
        left_x = int(w * 0.07)
        conv_w = int(w * 0.26)
        p.fillRect(left_x, 0, conv_w, h, QColor("#E7E7E7"))
        p.setPen(QColor("#111111"))
        p.setFont(QFont("Microsoft YaHei UI", 12))
        p.drawText(left_x + 16, 110, "张三联系人不应读出")
        p.drawText(left_x + 16, 170, "测试历史会话列表")

        # 3. 右侧主聊天区域 (33% ~ 100%)
        chat_x = int(w * 0.33)
        chat_w = w - chat_x
        p.fillRect(chat_x, 0, chat_w, h, QColor("#F5F5F5"))

        # 3a. 顶部标题条（注意外层包含 Windows 标题栏约 31px，真实微信 4.x 为无边框自绘顶栏）
        hdr_h = int(h * 0.11)
        p.fillRect(chat_x, 0, chat_w, hdr_h, QColor("#F5F5F5"))
        p.setPen(QColor("#18181B"))
        p.setFont(QFont("Microsoft YaHei UI", 14, QFont.Weight.DemiBold))
        p.drawText(chat_x + 22, int(hdr_h * 0.52), "产品研发群")

        # 3b. 中间消息区 (10% ~ 76%)
        msg_top = hdr_h
        # 居中时间戳
        p.setPen(QColor("#888888"))
        p.setFont(QFont("Microsoft YaHei UI", 10))
        p.drawText(
            QRect(chat_x, msg_top + 14, chat_w, 24),
            Qt.AlignmentFlag.AlignCenter,
            "18:05",
        )

        # 他人消息：左侧彩色头像 + 上方灰色昵称 + 两行白色气泡
        p.fillRect(chat_x + 16, msg_top + 54, 36, 36, QColor("#3B82F6"))
        p.setPen(QColor("#777777"))
        p.setFont(QFont("Microsoft YaHei UI", 10))
        p.drawText(chat_x + 68, msg_top + 66, "林经理")

        p.setBrush(QColor("#FFFFFF"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(chat_x + 64, msg_top + 74, 340, 68, 6, 6)
        p.setPen(QColor("#111111"))
        p.setFont(QFont("Microsoft YaHei UI", 12))
        p.drawText(chat_x + 76, msg_top + 100, "请明天下午三点前提交")
        p.drawText(chat_x + 76, msg_top + 128, "桌面端阶段验收报告")

        # 自己消息：右侧彩色头像 + 微信绿色气泡 (#95EC69)
        p.fillRect(w - 56, msg_top + 178, 36, 36, QColor("#F59E0B"))
        p.setBrush(QColor("#95EC69"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(w - 220, msg_top + 178, 150, 42, 6, 6)
        p.setPen(QColor("#111111"))
        p.setFont(QFont("Microsoft YaHei UI", 12))
        p.drawText(w - 200, msg_top + 205, "好的马上处理")

        # 3c. 底部输入草稿区 (76% ~ 100%) —— ROI 必须剔除
        input_y = int(h * 0.76)
        p.fillRect(chat_x, input_y, chat_w, h - input_y, QColor("#FFFFFF"))
        p.setPen(QColor("#333333"))
        p.setFont(QFont("Microsoft YaHei UI", 12))
        p.drawText(chat_x + 24, input_y + 52, "未发送草稿绝不能读出")
        p.end()


def test_printwindow_four_states_and_ocr_pipeline() -> None:
    """实测 PrintWindow 四种窗口状态（正常/被遮挡/最小化/隐藏）及完整 OCR 版面解析流水线。"""
    qt_app = _qapp()
    win = _MockWeChat4Window()
    cover = QWidget()
    cover.setWindowTitle("遮挡测试窗口")
    cover.resize(500, 400)

    try:
        # 1. 正常显示态捕获 + OCR 全流水线
        win.move(100, 100)
        win.show()
        for _ in range(8):
            qt_app.processEvents()

        hwnd = int(win.winId())
        cap_normal = capture_window_printwindow(hwnd, check_occlusion=True)
        assert cap_normal.status == CaptureStatus.OK
        assert cap_normal.ok is True
        assert cap_normal.image_rgb is not None

        roi_cfg = WeChatRoiConfig(layout_mode="main")
        msg_roi, _ = crop_normalized_roi(cap_normal.image_rgb, roi_cfg.message_ratios("main"))
        hdr_roi, _ = crop_normalized_roi(cap_normal.image_rgb, roi_cfg.header_ratios("main"))

        ocr = get_local_ocr_engine()
        hdr_boxes = ocr.recognize(hdr_roi, min_score=0.50)
        msg_boxes = ocr.recognize(msg_roi, min_score=0.50)
        conv_title, messages = parse_wechat_message_roi(msg_roi, msg_boxes, hdr_boxes)

        assert "产品研发群" in conv_title
        joined_all = " ".join(m.content for m in messages)
        assert "联系人不应读出" not in joined_all
        assert "草稿绝不能读出" not in joined_all

        incoming_msgs = [m for m in messages if m.direction == MessageDirection.INCOMING]
        outgoing_msgs = [m for m in messages if m.direction == MessageDirection.OUTGOING]
        assert len(incoming_msgs) >= 1
        assert "提交" in incoming_msgs[0].content and "验收报告" in incoming_msgs[0].content
        assert incoming_msgs[0].timestamp == "18:05"
        assert incoming_msgs[0].sender == "林经理"
        assert len(outgoing_msgs) >= 1
        assert "马上处理" in outgoing_msgs[0].content
        assert outgoing_msgs[0].sender == "我"

        # 2. 被遮挡态捕获（另一窗口覆盖在上方，PrintWindow 仍只抓目标窗）
        cover.move(140, 120)
        cover.show()
        cover.raise_()
        for _ in range(6):
            qt_app.processEvents()
        cap_occ = capture_window_printwindow(hwnd, check_occlusion=True)
        assert cap_occ.status in (CaptureStatus.OK_OCCLUDED, CaptureStatus.OK)
        assert cap_occ.ok is True

        # 3. 最小化态检测
        cover.hide()
        win.showMinimized()
        for _ in range(6):
            qt_app.processEvents()
        cap_min = capture_window_printwindow(hwnd, check_occlusion=False)
        assert cap_min.status == CaptureStatus.MINIMIZED
        assert cap_min.ok is False

        # 4. 托盘隐藏态检测
        win.showNormal()
        win.hide()
        for _ in range(6):
            qt_app.processEvents()
        cap_hidden = capture_window_printwindow(hwnd, check_occlusion=False)
        assert cap_hidden.status == CaptureStatus.TRAY_HIDDEN
        assert cap_hidden.ok is False
    finally:
        cover.close()
        win.close()
        qt_app.processEvents()


def test_ambiguous_direction_returns_unknown() -> None:
    """气泡位置居中、无绿色特征且无头像证据时必须返回 UNKNOWN。"""
    roi = np.full((300, 600, 3), 245, dtype=np.uint8)
    boxes = [OcrTextBox(x1=210, y1=120, x2=390, y2=146, text="这是一条位置居中的提示文本", score=0.95)]
    _, msgs = parse_wechat_message_roi(roi, boxes)
    assert len(msgs) == 1
    assert msgs[0].direction == MessageDirection.UNKNOWN


def test_incremental_baseline_repeated_content_and_frame_skip() -> None:
    """验证首次历史基线、相同正文重复发送不误合并、向上翻历史不误报及静止帧跳过。"""
    detector = FrameChangeDetector(diff_threshold=1.5)
    img1 = np.full((120, 160, 3), 240, dtype=np.uint8)
    changed1, _ = detector.has_changed(img1)
    changed2, _ = detector.has_changed(img1.copy())
    img2 = img1.copy()
    img2[20:80, 20:100] = 60
    changed3, _ = detector.has_changed(img2)
    assert (changed1, changed2, changed3) == (True, False, True)

    tracker = IncrementalMessageTracker()
    m1 = VisibleMessage(content="请发一下周报", sender="王工", direction=MessageDirection.INCOMING)
    m2 = VisibleMessage(content="收到", sender="我", direction=MessageDirection.OUTGOING)
    m2_repeat = VisibleMessage(content="收到", sender="我", direction=MessageDirection.OUTGOING)
    m3 = VisibleMessage(content="马上发你", sender="我", direction=MessageDirection.OUTGOING)

    # 首次启动建立基线：不把历史消息当新增
    r1 = tracker.update([m1, m2], conversation_key="产品群")
    assert r1.is_baseline is True
    assert r1.baseline_count == 2
    assert r1.new_messages == []

    # 连续两次发送完全相同的“收到”：第二条必须识别为新增，绝不能因正文相同而丢弃
    r2 = tracker.update([m1, m2, m2_repeat], conversation_key="产品群")
    assert r2.is_baseline is False
    assert len(r2.new_messages) == 1
    assert r2.new_messages[0].content == "收到"

    # 窗口下滚一条并出现新消息“马上发你”
    r3 = tracker.update([m2, m2_repeat, m3], conversation_key="产品群")
    assert len(r3.new_messages) == 1
    assert r3.new_messages[0].content == "马上发你"

    # 向上翻看历史记录：不应误报为新增
    m0 = VisibleMessage(content="更早的历史记录", sender="王工", direction=MessageDirection.INCOMING)
    r4 = tracker.update([m0, m2, m2_repeat], conversation_key="产品群")
    assert r4.new_messages == []

    # 切换会话：重建历史基线，不误报新会话的旧记录
    r5 = tracker.update([VisibleMessage(content="别的群历史消息", direction=MessageDirection.INCOMING)], conversation_key="运维群")
    assert r5.is_baseline is True
    assert r5.new_messages == []


def test_wechat_roi_persistence_and_dialog_controls(settings_service) -> None:
    """验证动态 ROI 配置持久化及可视化配置弹窗滑块交互不崩溃。"""
    from deskmind.collectors.manager import MonitorManager
    from deskmind.ui.widgets.wechat_roi_dialog import WeChatRoiDialog

    qt_app = _qapp()
    manager = MonitorManager(settings_service)
    try:
        custom = WeChatRoiConfig(
            layout_mode="main",
            main_left=0.35,
            main_right=0.96,
            main_top=0.11,
            main_bottom=0.74,
        )
        manager.update_wechat_roi(custom)

        # 重新创建 manager 验证 SQLite app_settings 持久化生效
        manager2 = MonitorManager(settings_service)
        try:
            loaded = manager2.get_wechat_roi()
            assert loaded.layout_mode == "main"
            assert abs(loaded.main_left - 0.35) < 1e-6
            assert abs(loaded.main_bottom - 0.74) < 1e-6

            dlg = WeChatRoiDialog(manager2, target_hwnd=None, window_title="微信")
            dlg.left_slider.setValue(38)
            qt_app.processEvents()
            assert dlg.left_val.text() == "38%"
            dlg.close()
        finally:
            manager2.shutdown()
    finally:
        manager.shutdown()
