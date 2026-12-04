"""微信动态 ROI 区域配置与内存可视化预览弹窗。

隐私约束：
- 仅通过 PrintWindow 捕获单个选中的微信窗口到内存；
- 预览画面仅存于 QImage 内存对象中，绝不写入任何磁盘文件。
"""

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from deskmind.collectors.manager import MonitorManager
from deskmind.collectors.models import CaptureResult, WeChatRoiConfig
from deskmind.collectors.window_capture import compute_wechat_roi_rects
from deskmind.ui.icons import lucide_icon
from deskmind.ui.tokens import LIGHT_TOKENS


class _RoiPreviewCanvas(QWidget):
    """在内存画面（或示意图）上实时绘制微信标题区与消息区 ROI 框选覆盖层。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(460, 340)
        self._pixmap: QPixmap | None = None
        self._source_size: tuple[int, int] = (960, 640)
        self._window_title: str = "微信"
        self._roi_config = WeChatRoiConfig()

    def set_capture_frame(
        self, capture: CaptureResult | None, window_title: str = "微信"
    ) -> None:
        self._window_title = window_title or "微信"
        if capture is not None and capture.ok and capture.image_rgb is not None:
            rgb = capture.image_rgb
            h, w, ch = rgb.shape
            bytes_per_line = ch * w
            qimg = QImage(
                rgb.data, w, h, bytes_per_line, QImage.Format.Format_RGB888
            ).copy()
            self._pixmap = QPixmap.fromImage(qimg)
            self._source_size = (w, h)
        else:
            self._pixmap = None
            self._source_size = (960, 640)
        self.update()

    def set_roi_config(self, config: WeChatRoiConfig) -> None:
        self._roi_config = config.model_copy(deep=True)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: ARG002
        t = LIGHT_TOKENS
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        canvas_rect = self.rect().adjusted(4, 4, -4, -4)
        p.fillRect(canvas_rect, QColor("#E5E7EB"))

        src_w, src_h = self._source_size
        scale = min(canvas_rect.width() / max(1, src_w), canvas_rect.height() / max(1, src_h))
        draw_w = src_w * scale
        draw_h = src_h * scale
        ox = canvas_rect.left() + (canvas_rect.width() - draw_w) / 2.0
        oy = canvas_rect.top() + (canvas_rect.height() - draw_h) / 2.0
        target_rect = QRectF(ox, oy, draw_w, draw_h)

        if self._pixmap is not None:
            p.drawPixmap(target_rect.toRect(), self._pixmap)
        else:
            # 无实时画面时绘制微信三栏/单栏结构示意图，便于提前预调比例
            p.fillRect(target_rect, QColor("#F5F5F5"))
            mode = self._roi_config.resolve_mode(self._window_title, src_w)
            if mode == "main":
                p.fillRect(QRectF(ox, oy, draw_w * 0.07, draw_h), QColor("#2E2E2E"))
                p.fillRect(QRectF(ox + draw_w * 0.07, oy, draw_w * 0.26, draw_h), QColor("#E5E5E5"))
            p.setPen(QColor(t.text_muted))
            p.drawText(
                target_rect,
                Qt.AlignmentFlag.AlignCenter,
                "未获取到实时微信窗口画面（请先打开微信窗口并点击「刷新实时画面」）\n当前展示布局示意框选",
            )

        rects = compute_wechat_roi_rects(src_w, src_h, self._window_title, self._roi_config)
        hdr = rects["header_rect"]
        msg = rects["message_rect"]

        hdr_rf = QRectF(
            ox + hdr[0] * scale,
            oy + hdr[1] * scale,
            max(2.0, (hdr[2] - hdr[0]) * scale),
            max(2.0, (hdr[3] - hdr[1]) * scale),
        )
        msg_rf = QRectF(
            ox + msg[0] * scale,
            oy + msg[1] * scale,
            max(2.0, (msg[2] - msg[0]) * scale),
            max(2.0, (msg[3] - msg[1]) * scale),
        )

        # 半透明遮罩排除区域（左侧列表与底部输入区）
        shade = QColor(15, 23, 42, 72)
        if msg_rf.left() > target_rect.left():
            p.fillRect(
                QRectF(
                    target_rect.left(),
                    target_rect.top(),
                    msg_rf.left() - target_rect.left(),
                    target_rect.height(),
                ),
                shade,
            )
        if target_rect.bottom() > msg_rf.bottom():
            p.fillRect(
                QRectF(
                    msg_rf.left(),
                    msg_rf.bottom(),
                    target_rect.right() - msg_rf.left(),
                    target_rect.bottom() - msg_rf.bottom(),
                ),
                shade,
            )

        # 标题区 ROI（克制蓝紫虚线）
        p.setPen(QPen(QColor(t.accent), 1.8, Qt.PenStyle.DashLine))
        p.setBrush(QColor(94, 106, 210, 26))
        p.drawRect(hdr_rf)

        # 消息区 ROI（语义绿实线）
        p.setPen(QPen(QColor(t.success), 2.2, Qt.PenStyle.SolidLine))
        p.setBrush(QColor(22, 163, 74, 22))
        p.drawRect(msg_rf)

        # 角落标签
        p.setPen(QColor("#FFFFFF"))
        tag_rect = QRectF(msg_rf.left() + 6, msg_rf.top() + 6, 138, 22)
        p.fillRect(tag_rect, QColor(22, 163, 74, 215))
        p.drawText(tag_rect, Qt.AlignmentFlag.AlignCenter, f"消息区 ROI ({rects['resolved_mode']})")

        p.end()


class WeChatRoiDialog(QDialog):
    """微信动态 ROI 参数调整与内存可视化预览对话框。"""

    def __init__(
        self,
        monitor_manager: MonitorManager,
        target_hwnd: int | None,
        window_title: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.monitor_manager = monitor_manager
        self.target_hwnd = target_hwnd
        self.window_title = window_title or "微信"
        self._config = monitor_manager.get_wechat_roi()
        self._syncing = False

        self.setWindowTitle("微信 PC 局部采集区域 (ROI) 可视化配置")
        self.resize(820, 560)
        self.setModal(True)

        self._build_ui()
        self._load_sliders_from_config()
        if self.target_hwnd is not None:
            self._refresh_live_preview()

    def _build_ui(self) -> None:
        t = LIGHT_TOKENS
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        # 顶部模式与刷新栏
        top = QHBoxLayout()
        top.setSpacing(10)

        mode_lbl = QLabel("布局模式", self)
        self.mode_combo = QComboBox(self)
        self.mode_combo.addItem("自动识别（按窗口标题/宽度）", "auto")
        self.mode_combo.addItem("主窗口模式（剔除左侧会话栏）", "main")
        self.mode_combo.addItem("独立聊天窗模式（单栏）", "standalone")
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)

        self.refresh_btn = QPushButton("刷新实时画面", self)
        self.refresh_btn.setIcon(lucide_icon("refresh-cw", t.text_secondary, 13))
        self.refresh_btn.setIconSize(QSize(13, 13))
        self.refresh_btn.clicked.connect(self._refresh_live_preview)

        reset_btn = QPushButton("恢复默认", self)
        reset_btn.clicked.connect(self._reset_defaults)

        privacy_badge = QLabel("仅内存单窗预览 · 不落盘", self)
        privacy_badge.setObjectName("BadgeUnconfigured")

        top.addWidget(mode_lbl)
        top.addWidget(self.mode_combo)
        top.addWidget(self.refresh_btn)
        top.addWidget(reset_btn)
        top.addStretch(1)
        top.addWidget(privacy_badge)
        root.addLayout(top)

        # 状态提示
        self.status_lbl = QLabel("拖动右侧滑块可实时调整消息区与标题区裁剪范围（绿色为消息区，虚线为会话标题区）。", self)
        self.status_lbl.setObjectName("MutedLabel")
        root.addWidget(self.status_lbl)

        # 主体：左侧画布 + 右侧滑块面板
        body = QHBoxLayout()
        body.setSpacing(14)

        self.canvas = _RoiPreviewCanvas(self)
        body.addWidget(self.canvas, 3)

        ctrl_card = QFrame(self)
        ctrl_card.setObjectName("SurfaceCard")
        ctrl_card.setFixedWidth(250)
        ctrl_layout = QVBoxLayout(ctrl_card)
        ctrl_layout.setContentsMargins(14, 14, 14, 14)
        ctrl_layout.setSpacing(10)

        ctrl_title = QLabel("区域边界比例 (%)", ctrl_card)
        ctrl_title.setObjectName("SectionTitle")
        ctrl_layout.addWidget(ctrl_title)

        form = QFormLayout()
        form.setSpacing(10)

        self.left_slider, self.left_val = self._make_slider(0, 75, ctrl_card)
        self.right_slider, self.right_val = self._make_slider(25, 100, ctrl_card)
        self.top_slider, self.top_val = self._make_slider(3, 55, ctrl_card)
        self.bottom_slider, self.bottom_val = self._make_slider(30, 98, ctrl_card)
        self.hdr_bottom_slider, self.hdr_bottom_val = self._make_slider(4, 25, ctrl_card)

        form.addRow("左边界", self._slider_row(self.left_slider, self.left_val))
        form.addRow("右边界", self._slider_row(self.right_slider, self.right_val))
        form.addRow("上边界", self._slider_row(self.top_slider, self.top_val))
        form.addRow("下边界", self._slider_row(self.bottom_slider, self.bottom_val))
        form.addRow("标题底边", self._slider_row(self.hdr_bottom_slider, self.hdr_bottom_val))
        ctrl_layout.addLayout(form)

        tip = QLabel(
            "建议：\n1. 左边界避开左侧会话列表\n2. 下边界避开底部文字输入框\n3. 保留消息区最左侧与最右侧头像带以提升发送方向准确率",
            ctrl_card,
        )
        tip.setWordWrap(True)
        tip.setObjectName("MutedLabel")
        ctrl_layout.addSpacing(8)
        ctrl_layout.addWidget(tip)
        ctrl_layout.addStretch(1)

        body.addWidget(ctrl_card)
        root.addLayout(body, 1)

        # 底部确认栏
        foot = QHBoxLayout()
        foot.addStretch(1)
        cancel_btn = QPushButton("取消", self)
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("保存 ROI 配置", self)
        save_btn.setObjectName("PrimaryButton")
        save_btn.clicked.connect(self._save_and_accept)
        foot.addWidget(cancel_btn)
        foot.addWidget(save_btn)
        root.addLayout(foot)

    def _make_slider(
        self, low: int, high: int, parent: QWidget
    ) -> tuple[QSlider, QLabel]:
        slider = QSlider(Qt.Orientation.Horizontal, parent)
        slider.setRange(low, high)
        val_lbl = QLabel("0%", parent)
        val_lbl.setFixedWidth(36)
        slider.valueChanged.connect(self._on_slider_changed)
        return (slider, val_lbl)

    def _slider_row(self, slider: QSlider, val_lbl: QLabel) -> QWidget:
        w = QWidget(self)
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(slider, 1)
        lay.addWidget(val_lbl)
        return w

    def _active_edit_mode(self) -> str:
        raw = str(self.mode_combo.currentData() or "auto")
        if raw == "standalone":
            return "standalone"
        return "main"

    def _load_sliders_from_config(self) -> None:
        self._syncing = True
        try:
            idx = self.mode_combo.findData(self._config.layout_mode)
            if idx >= 0:
                self.mode_combo.setCurrentIndex(idx)
            left, top, right, bottom = self._config.message_ratios(self._active_edit_mode())
            self.left_slider.setValue(int(round(left * 100)))
            self.right_slider.setValue(int(round(right * 100)))
            self.top_slider.setValue(int(round(top * 100)))
            self.bottom_slider.setValue(int(round(bottom * 100)))
            self.hdr_bottom_slider.setValue(int(round(self._config.header_bottom * 100)))
            self._refresh_slider_labels()
            self.canvas.set_roi_config(self._config)
        finally:
            self._syncing = False

    def _refresh_slider_labels(self) -> None:
        self.left_val.setText(f"{self.left_slider.value()}%")
        self.right_val.setText(f"{self.right_slider.value()}%")
        self.top_val.setText(f"{self.top_slider.value()}%")
        self.bottom_val.setText(f"{self.bottom_slider.value()}%")
        self.hdr_bottom_val.setText(f"{self.hdr_bottom_slider.value()}%")

    def _on_mode_changed(self) -> None:
        if self._syncing:
            return
        self._config.layout_mode = str(self.mode_combo.currentData() or "auto")
        self._load_sliders_from_config()

    def _on_slider_changed(self) -> None:
        if self._syncing:
            return
        self._refresh_slider_labels()
        left = self.left_slider.value() / 100.0
        right = max(left + 0.12, self.right_slider.value() / 100.0)
        top = self.top_slider.value() / 100.0
        bottom = max(top + 0.15, self.bottom_slider.value() / 100.0)
        hdr_bottom = min(top, self.hdr_bottom_slider.value() / 100.0)

        if self._active_edit_mode() == "standalone":
            self._config.standalone_left = left
            self._config.standalone_right = min(1.0, right)
            self._config.standalone_top = top
            self._config.standalone_bottom = min(1.0, bottom)
        else:
            self._config.main_left = left
            self._config.main_right = min(1.0, right)
            self._config.main_top = top
            self._config.main_bottom = min(1.0, bottom)
        self._config.header_bottom = max(0.04, hdr_bottom)
        self.canvas.set_roi_config(self._config)

    def _reset_defaults(self) -> None:
        self._config = WeChatRoiConfig()
        self._load_sliders_from_config()

    def _refresh_live_preview(self) -> None:
        if self.target_hwnd is None:
            self.status_lbl.setText("当前未选中可用微信窗口句柄，展示默认示意图。")
            self.canvas.set_capture_frame(None, self.window_title)
            return
        self.refresh_btn.setEnabled(False)
        self.status_lbl.setText(f"正在通过 PrintWindow 捕获 HWND={self.target_hwnd} 实时预览（仅存内存）...")

        def _on_captured(cap: CaptureResult) -> None:
            self.refresh_btn.setEnabled(True)
            self.canvas.set_capture_frame(cap, self.window_title)
            self.status_lbl.setText(f"预览状态：{cap.status.label} — {cap.message}")

        def _on_err(msg: str) -> None:
            self.refresh_btn.setEnabled(True)
            self.status_lbl.setText(f"捕获预览失败：{msg}")

        self.monitor_manager.capture_wechat_preview_async(
            hwnd=self.target_hwnd,
            on_success=_on_captured,
            on_error=_on_err,
            owner=self,
        )

    def _save_and_accept(self) -> None:
        self.monitor_manager.update_wechat_roi(self._config)
        self.accept()
