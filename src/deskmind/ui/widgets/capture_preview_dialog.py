"""快捷截图识别结果预览对话框（内存截图预览 + 结构化消息 + 低置信度标记 + 手动确认建任务）。

严格约束：
- 仅在内存中渲染用户框选区域的截图预览，绝不落盘、绝不改剪贴板。
- 对低置信度 OCR 内容做显式高亮标记。
- 不确定的发送人、时间、方向如实展示为 null / 未知。
- 预留 Qwen3.5 AI 分析按钮，但本轮不自动执行 AI，也不自动创建任务。
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from deskmind.ai.models import AiAnalysisResponse, OcrTaskAnalysisInput
from deskmind.capture.ocr_service import (
    OcrLineItem,
    ScreenshotOcrResult,
    StructuredChatMessage,
)
from deskmind.collectors.models import MessageDirection
from deskmind.ui.icons import lucide_icon, lucide_pixmap
from deskmind.ui.tokens import LIGHT_TOKENS


class _MemoryImagePreview(QLabel):
    """在内存中缩放展示局部截图，并支持叠加绘制 OCR 检测框与低置信度高亮。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._base_pixmap: QPixmap | None = None
        self._ocr_lines: list[OcrLineItem] = []
        self._show_boxes = True
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(260, 220)
        t = LIGHT_TOKENS
        self.setStyleSheet(
            f"background-color: {t.bg_surface_subtle}; border: 1px solid {t.border_hairline}; "
            "border-radius: 8px;"
        )
        self.setText("等待截图预览...")

    def set_screenshot(self, pixmap: QPixmap) -> None:
        self._base_pixmap = pixmap
        self._ocr_lines = []
        self._refresh_render()

    def set_ocr_boxes(self, lines: list[OcrLineItem]) -> None:
        self._ocr_lines = list(lines)
        self._refresh_render()

    def set_show_boxes(self, show: bool) -> None:
        self._show_boxes = show
        self._refresh_render()

    def clear_image(self) -> None:
        self._base_pixmap = None
        self._ocr_lines = []
        self.setPixmap(QPixmap())

    def resizeEvent(self, event) -> None:  # noqa: ARG002
        super().resizeEvent(event)
        self._refresh_render()

    def _refresh_render(self) -> None:
        if self._base_pixmap is None or self._base_pixmap.isNull():
            return
        canvas = QPixmap(self._base_pixmap)
        if self._show_boxes and self._ocr_lines:
            painter = QPainter(canvas)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            for item in self._ocr_lines:
                x1, y1, x2, y2 = item.bbox
                if item.is_low_confidence:
                    pen = QPen(QColor(LIGHT_TOKENS.danger), 2.0)
                    fill = QColor(220, 38, 38, 34)
                else:
                    pen = QPen(QColor(LIGHT_TOKENS.success), 1.6)
                    fill = QColor(22, 163, 74, 22)
                painter.setPen(pen)
                painter.setBrush(fill)
                painter.drawRect(QRectF(x1, y1, max(1, x2 - x1), max(1, y2 - y1)))
            painter.end()

        avail = self.contentsRect().size()
        target_w = max(120, avail.width() - 12)
        target_h = max(120, avail.height() - 12)
        scaled = canvas.scaled(
            target_w,
            target_h,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.setPixmap(scaled)


class CapturePreviewDialog(QDialog):
    """展示内存截图预览、结构化聊天消息、原始 OCR 行，并支持重新框选与手动确认建任务。"""

    reselect_requested = Signal()
    create_task_requested = Signal(object)  # StructuredChatMessage | None
    ai_preview_requested = Signal(object)  # OcrTaskAnalysisInput

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ocr_result: ScreenshotOcrResult | None = None
        self.setWindowTitle("DeskMind · 快捷截图识别结果预览")
        self.resize(920, 600)
        self.setMinimumSize(760, 480)
        self.setWindowFlags(
            self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint
        )
        self._build_ui()

    @property
    def ocr_result(self) -> ScreenshotOcrResult | None:
        return self._ocr_result

    def _build_ui(self) -> None:
        t = LIGHT_TOKENS
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # 顶部摘要条
        header = QFrame(self)
        header.setObjectName("SurfaceCard")
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(14, 10, 14, 10)
        h_layout.setSpacing(10)

        h_icon = QLabel(header)
        h_icon.setPixmap(lucide_pixmap("eye", t.accent, 18))

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        self.header_title = QLabel("本地 RapidOCR 识别结果预览", header)
        self.header_title.setObjectName("SectionTitle")
        self.header_sub = QLabel(
            "截图仅保存在内存、不落盘、不修改剪贴板、不上传云端。",
            header,
        )
        self.header_sub.setObjectName("MutedLabel")
        title_col.addWidget(self.header_title)
        title_col.addWidget(self.header_sub)

        self.status_badge = QLabel("识别中...", header)
        self.status_badge.setObjectName("BadgeUnconfigured")

        h_layout.addWidget(h_icon)
        h_layout.addLayout(title_col, 1)
        h_layout.addWidget(self.status_badge)
        root.addWidget(header)

        # 中间左右分栏：左为内存截图预览，右为结构化消息与原始 OCR 文本
        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.setHandleWidth(8)

        left_card = QFrame(splitter)
        left_card.setObjectName("SurfaceCard")
        l_layout = QVBoxLayout(left_card)
        l_layout.setContentsMargins(12, 10, 12, 10)
        l_layout.setSpacing(8)

        l_head = QHBoxLayout()
        l_title = QLabel("选区内存预览", left_card)
        l_title.setStyleSheet(f"color: {t.text_primary}; font-size: 13px; font-weight: 600;")
        self.overlay_boxes_check = QCheckBox("标注 OCR 框（红=低置信度）", left_card)
        self.overlay_boxes_check.setChecked(True)
        self.overlay_boxes_check.toggled.connect(self._on_toggle_boxes)
        l_head.addWidget(l_title)
        l_head.addStretch(1)
        l_head.addWidget(self.overlay_boxes_check)
        l_layout.addLayout(l_head)

        self.image_preview = _MemoryImagePreview(left_card)
        l_layout.addWidget(self.image_preview, 1)

        self.meta_label = QLabel("尺寸：--", left_card)
        self.meta_label.setObjectName("MutedLabel")
        self.meta_label.setWordWrap(True)
        l_layout.addWidget(self.meta_label)

        right_card = QFrame(splitter)
        right_card.setObjectName("SurfaceCard")
        r_layout = QVBoxLayout(right_card)
        r_layout.setContentsMargins(12, 10, 12, 10)
        r_layout.setSpacing(8)

        self.warning_banner = QLabel("", right_card)
        self.warning_banner.setWordWrap(True)
        self.warning_banner.setVisible(False)
        r_layout.addWidget(self.warning_banner)

        self.tabs = QTabWidget(right_card)

        # Tab 1: 结构化聊天消息
        self.message_list = QListWidget(self.tabs)
        self.message_list.setSpacing(6)
        self.message_list.setStyleSheet(
            f"QListWidget {{ background-color: {t.bg_surface_subtle}; "
            f"border: 1px solid {t.border_hairline}; border-radius: 7px; padding: 6px; }}"
            f"QListWidget::item {{ background-color: {t.bg_surface}; "
            f"border: 1px solid {t.border_hairline}; border-radius: 7px; padding: 8px; }}"
            f"QListWidget::item:selected {{ border: 1.5px solid {t.accent}; "
            f"background-color: {t.accent_soft}; }}"
        )
        self.tabs.addTab(self.message_list, "结构化消息 (0)")

        # Tab 2: 原始 OCR 文本框（含坐标与置信度）
        self.raw_ocr_view = QPlainTextEdit(self.tabs)
        self.raw_ocr_view.setReadOnly(True)
        self.raw_ocr_view.setStyleSheet(
            f"background-color: {t.bg_surface_subtle}; border: 1px solid {t.border_hairline}; "
            f"border-radius: 7px; color: {t.text_primary}; font-size: 12px;"
        )
        self.tabs.addTab(self.raw_ocr_view, "原始 OCR 文本与坐标 (0)")

        r_layout.addWidget(self.tabs, 1)

        # 预留 AI 提示信息条（仅点击预留按钮后显示，本轮不自动执行）
        self.ai_notice_label = QLabel("", right_card)
        self.ai_notice_label.setWordWrap(True)
        self.ai_notice_label.setVisible(False)
        self.ai_notice_label.setStyleSheet(
            f"background-color: {t.accent_soft}; color: {t.accent_text}; "
            f"border: 1px solid {t.border_hairline}; border-radius: 6px; padding: 6px 10px; font-size: 12px;"
        )
        r_layout.addWidget(self.ai_notice_label)

        splitter.addWidget(left_card)
        splitter.addWidget(right_card)
        splitter.setSizes([350, 530])
        root.addWidget(splitter, 1)

        # 底部操作行
        foot = QHBoxLayout()
        foot.setSpacing(8)

        self.reselect_btn = QPushButton("重新框选", self)
        self.reselect_btn.setIcon(lucide_icon("refresh-cw", t.text_secondary, 13))
        self.reselect_btn.setIconSize(QSize(13, 13))
        self.reselect_btn.clicked.connect(self._on_reselect)

        self.ai_btn = QPushButton("AI 任务分析（预留 Qwen3.5）", self)
        self.ai_btn.setIcon(lucide_icon("sparkles", t.accent, 13))
        self.ai_btn.setIconSize(QSize(13, 13))
        self.ai_btn.setEnabled(False)
        self.ai_btn.clicked.connect(self._on_ai_preview_clicked)

        self.create_task_btn = QPushButton("手动确认创建任务...", self)
        self.create_task_btn.setObjectName("PrimaryButton")
        self.create_task_btn.setIcon(lucide_icon("plus", "#FFFFFF", 13))
        self.create_task_btn.setIconSize(QSize(13, 13))
        self.create_task_btn.setEnabled(False)
        self.create_task_btn.clicked.connect(self._on_create_task_clicked)

        self.close_btn = QPushButton("关闭", self)
        self.close_btn.clicked.connect(self.close)

        foot.addWidget(self.reselect_btn)
        foot.addStretch(1)
        foot.addWidget(self.ai_btn)
        foot.addWidget(self.create_task_btn)
        foot.addWidget(self.close_btn)
        root.addLayout(foot)

    def show_loading(
        self,
        pixmap: QPixmap,
        logical_rect: tuple[int, int, int, int],
        pixel_size: tuple[int, int],
        dpr: float,
        screen_names: list[str],
    ) -> None:
        """在后台 RapidOCR 运行前立即显示内存截图预览与加载提示。"""
        t = LIGHT_TOKENS
        self._ocr_result = None
        self.image_preview.set_screenshot(pixmap)
        self.message_list.clear()
        self.raw_ocr_view.setPlainText("正在使用本地 RapidOCR (CPU) 执行识别，请稍候...")
        self.tabs.setTabText(0, "结构化消息 (...)")
        self.tabs.setTabText(1, "原始 OCR 文本与坐标 (...)")
        self.status_badge.setText("本地 OCR 识别中...")
        self.status_badge.setStyleSheet(
            f"background-color: {t.info_soft}; color: {t.info}; "
            "border-radius: 5px; padding: 3px 9px; font-size: 11px; font-weight: 600;"
        )
        screens_str = ", ".join(screen_names) if screen_names else "-"
        self.meta_label.setText(
            f"选区：{pixel_size[0]}×{pixel_size[1]} 物理px"
            f"（逻辑 {logical_rect[2]}×{logical_rect[3]} · {int(round(dpr * 100))}% DPI · {screens_str}）"
        )
        self.warning_banner.setVisible(False)
        self.ai_notice_label.setVisible(False)
        self.ai_btn.setEnabled(False)
        self.create_task_btn.setEnabled(False)

    def set_ocr_result(self, result: ScreenshotOcrResult) -> None:
        """展示本地 RapidOCR 结构化识别结果、低置信度标记或缺失依赖安装提示。"""
        t = LIGHT_TOKENS
        self._ocr_result = result
        self.image_preview.set_ocr_boxes(result.ocr_lines)
        self.message_list.clear()
        self.ai_notice_label.setVisible(False)

        screens_str = ", ".join(result.screen_names) if result.screen_names else "-"
        self.meta_label.setText(
            f"尺寸：{result.image_width}×{result.image_height} px · "
            f"DPI {int(round(result.dpr * 100))}% · 显示器：{screens_str} · "
            f"识别耗时：{result.elapsed_ms:.0f}ms"
        )

        if not result.ok:
            self.status_badge.setText("识别失败")
            self.status_badge.setStyleSheet(
                f"background-color: {t.danger_soft}; color: {t.danger}; "
                "border-radius: 5px; padding: 3px 9px; font-size: 11px; font-weight: 600;"
            )
            msg = result.error or "本地 OCR 识别失败"
            if result.install_hint:
                msg += f"\n安装命令：{result.install_hint}"
            self.warning_banner.setText(msg)
            self.warning_banner.setStyleSheet(
                f"background-color: {t.danger_soft}; color: {t.danger}; "
                "border-radius: 6px; padding: 8px 10px; font-size: 12px; font-weight: 500;"
            )
            self.warning_banner.setVisible(True)
            self.raw_ocr_view.setPlainText(msg)
            self.tabs.setTabText(0, "结构化消息 (0)")
            self.tabs.setTabText(1, "原始 OCR 文本与坐标 (0)")
            self.ai_btn.setEnabled(False)
            self.create_task_btn.setEnabled(False)
            return

        if result.low_confidence_count > 0:
            self.warning_banner.setText(
                f"提示：检测到 {result.low_confidence_count} 处低置信度 OCR 内容（<{int(result.low_confidence_threshold * 100)}%），已在列表中以橙色/红色标记，请人工核对后再确认创建任务。"
            )
            self.warning_banner.setStyleSheet(
                f"background-color: {t.warning_soft}; color: {t.warning}; "
                "border-radius: 6px; padding: 7px 10px; font-size: 12px; font-weight: 500;"
            )
            self.warning_banner.setVisible(True)
        elif not result.messages:
            self.warning_banner.setText(
                "未在选中区域识别到有效聊天文本，可点击左下角「重新框选」重试。"
            )
            self.warning_banner.setStyleSheet(
                f"background-color: {t.bg_surface_subtle}; color: {t.text_secondary}; "
                "border-radius: 6px; padding: 7px 10px; font-size: 12px;"
            )
            self.warning_banner.setVisible(True)
        else:
            self.warning_banner.setVisible(False)

        self.status_badge.setText(
            f"识别完成 · {len(result.messages)} 条消息 / {len(result.ocr_lines)} 行"
        )
        self.status_badge.setStyleSheet(
            f"background-color: {t.success_soft}; color: {t.success}; "
            "border-radius: 5px; padding: 3px 9px; font-size: 11px; font-weight: 600;"
        )

        self.tabs.setTabText(0, f"结构化消息 ({len(result.messages)})")
        self.tabs.setTabText(1, f"原始 OCR 文本与坐标 ({len(result.ocr_lines)})")

        for idx, msg in enumerate(result.messages, start=1):
            dir_text = (
                f"{msg.direction.label} ({msg.direction.value})"
                if msg.direction == MessageDirection.UNKNOWN
                else msg.direction.label
            )
            sender_text = msg.sender if msg.sender is not None else "未知 (null)"
            ts_text = msg.timestamp if msg.timestamp is not None else "未知 (null)"
            conf_pct = int(round(msg.confidence * 100))
            low_badge = "  ⚠ 低置信度" if msg.is_low_confidence else ""
            header_line = (
                f"#{idx}  [{dir_text}]  发送人：{sender_text}  ·  时间：{ts_text}  ·  置信度：{conf_pct}%{low_badge}"
            )
            body_text = f"{header_line}\n{msg.content}"
            if msg.low_confidence_segments:
                body_text += f"\n（低置信度片段：{' / '.join(msg.low_confidence_segments)}）"

            item = QListWidgetItem(body_text)
            item.setData(Qt.ItemDataRole.UserRole, msg)
            if msg.is_low_confidence:
                item.setForeground(QColor(t.warning))
            self.message_list.addItem(item)

        if self.message_list.count() > 0:
            self.message_list.setCurrentRow(0)

        raw_lines: list[str] = []
        for idx, line in enumerate(result.ocr_lines, start=1):
            flag = " [低置信度]" if line.is_low_confidence else ""
            raw_lines.append(
                f"{idx:02d}. score={line.score:.3f}{flag}  bbox={line.bbox}  text={line.text}"
            )
        self.raw_ocr_view.setPlainText("\n".join(raw_lines) if raw_lines else "（无识别文本框）")

        has_content = bool(result.messages or result.raw_text.strip())
        self.ai_btn.setEnabled(has_content)
        self.create_task_btn.setEnabled(has_content)

    def show_ai_reserved_response(self, response: AiAnalysisResponse) -> None:
        """展示预留 AI 接口返回的提示状态（不自动创建任务）。"""
        self.ai_notice_label.setText(response.status_message)
        self.ai_notice_label.setVisible(True)

    def selected_message(self) -> StructuredChatMessage | None:
        cur = self.message_list.currentItem()
        if cur is not None:
            data = cur.data(Qt.ItemDataRole.UserRole)
            if isinstance(data, StructuredChatMessage):
                return data
        if self._ocr_result and self._ocr_result.messages:
            return self._ocr_result.messages[0]
        return None

    def _on_toggle_boxes(self, checked: bool) -> None:
        self.image_preview.set_show_boxes(checked)

    def _on_reselect(self) -> None:
        self.image_preview.clear_image()
        self.close()
        self.reselect_requested.emit()

    def _on_ai_preview_clicked(self) -> None:
        if self._ocr_result is None:
            return
        payload = OcrTaskAnalysisInput.from_ocr_result(self._ocr_result)
        self.ai_preview_requested.emit(payload)

    def _on_create_task_clicked(self) -> None:
        self.create_task_requested.emit(self.selected_message())

    def closeEvent(self, event) -> None:
        # 关闭预览时主动释放内存截图引用，确保不滞留像素缓存
        self.image_preview.clear_image()
        super().closeEvent(event)
