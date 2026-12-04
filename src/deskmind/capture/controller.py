"""全局快捷键截图识别流程总控器。

串联五大核心步骤（并预留第六步 Qwen3.5 任务分析接口，本轮不自动执行 AI）：
1. GlobalHotkeyManager（Win32 RegisterHotKey，默认 Ctrl+Alt+Q，支持冲突检测与后台触发）
2. ScreenshotOverlayCoordinator（多显示器、多 DPI 透明框选遮罩，ESC 取消，支持重选）
3. capture_region_in_memory（仅抓取用户选中矩形到内存 RGB，不落盘、不改剪贴板）
4. ScreenshotOcrService（RapidOCR 本地 CPU 推理，输出文本/坐标/置信度/低置信度标记与结构化消息）
5. CapturePreviewDialog（实时内存预览、结构化消息展示、重新框选、用户确认后手动创建任务与便签）
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from loguru import logger
from PySide6.QtCore import QObject, QRect, QTimer, Signal
from PySide6.QtWidgets import QMessageBox, QWidget

from deskmind.ai.models import OcrTaskAnalysisInput
from deskmind.ai.ollama_provider import OllamaProvider
from deskmind.capture.hotkey import (
    DEFAULT_CAPTURE_HOTKEY,
    GlobalHotkeyManager,
    HotkeyCheckResult,
    HotkeyStatus,
)
from deskmind.capture.ocr_service import (
    OcrEngineStatus,
    ScreenshotOcrResult,
    ScreenshotOcrService,
    StructuredChatMessage,
)
from deskmind.capture.region_capture import (
    capture_region_in_memory,
    rgb_array_to_qpixmap,
)
from deskmind.core.events import AppEventBus
from deskmind.core.workers import run_in_background
from deskmind.services.settings_service import SettingsService
from deskmind.services.task_service import TaskService
from deskmind.ui.widgets.capture_preview_dialog import CapturePreviewDialog
from deskmind.ui.widgets.screenshot_overlay import ScreenshotOverlayCoordinator
from deskmind.ui.widgets.task_dialog import TaskDialog

if TYPE_CHECKING:
    from deskmind.ui.note_manager import StickyNoteManager


class QuickCaptureController(QObject):
    """协调全局快捷键、透明框选遮罩、内存截图、本地 RapidOCR 与结果预览对话框。"""

    hotkey_status_changed = Signal(object)  # HotkeyCheckResult
    capture_completed = Signal(object)  # ScreenshotOcrResult
    capture_cancelled = Signal()
    history_updated = Signal()

    MAX_IN_MEMORY_HISTORY = 20

    def __init__(
        self,
        settings_service: SettingsService,
        task_service: TaskService | None = None,
        note_manager: "StickyNoteManager | None" = None,
        event_bus: AppEventBus | None = None,
        ocr_service: ScreenshotOcrService | None = None,
        hotkey_manager: GlobalHotkeyManager | None = None,
        overlay_coordinator: ScreenshotOverlayCoordinator | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings_service = settings_service
        self.task_service = task_service
        self.note_manager = note_manager
        self.event_bus = event_bus

        self.ocr_service = ocr_service or ScreenshotOcrService()
        self.hotkey_manager = hotkey_manager or GlobalHotkeyManager(self)
        self.overlay = overlay_coordinator or ScreenshotOverlayCoordinator(parent=self)

        self._preview_dialog: CapturePreviewDialog | None = None
        self._last_recognized_at: str = ""
        self._last_result_summary: ScreenshotOcrResult | None = None
        self._history: list[ScreenshotOcrResult] = []
        self._active_request_seq = 0
        self._stopped = False

        self.hotkey_manager.hotkey_triggered.connect(self.trigger_capture)
        self.hotkey_manager.status_changed.connect(self.hotkey_status_changed.emit)
        self.overlay.region_selected.connect(self._on_region_selected)
        self.overlay.cancelled.connect(self._on_overlay_cancelled)

        # 按当前持久化配置初始化全局快捷键状态
        self.apply_settings()

    @property
    def last_recognized_at(self) -> str:
        return self._last_recognized_at

    @property
    def last_result(self) -> ScreenshotOcrResult | None:
        return self._last_result_summary

    @property
    def history(self) -> list[ScreenshotOcrResult]:
        return list(self._history)

    @property
    def preview_dialog(self) -> CapturePreviewDialog | None:
        return self._preview_dialog

    def get_ocr_engine_status(self) -> OcrEngineStatus:
        """获取本地 RapidOCR 引擎状态与安装提示。"""
        return self.ocr_service.engine_status()

    def get_hotkey_status(self) -> HotkeyCheckResult:
        """获取当前全局快捷键注册状态。"""
        return self.hotkey_manager.last_result

    def get_reserved_ai_provider(self) -> OllamaProvider:
        """返回与当前设置对齐的预留 OllamaProvider（本轮不自动执行推理）。"""
        settings = self.settings_service.get_settings()
        return OllamaProvider(
            base_url=settings.ollama_base_url,
            model=settings.ollama_model or "qwen3.5:4b",
            enabled_for_execution=False,
        )

    def apply_settings(self) -> HotkeyCheckResult:
        """根据数据库中的持久化配置同步启用/关闭与快捷键注册状态。"""
        settings = self.settings_service.get_settings()
        shortcut = settings.quick_capture_hotkey or DEFAULT_CAPTURE_HOTKEY
        if not settings.quick_capture_history_enabled and self._history:
            self._history.clear()
            self._last_result_summary = None
            self.history_updated.emit()

        if settings.quick_capture_enabled:
            return self.hotkey_manager.register(shortcut)
        return self.hotkey_manager.unregister("快捷截图总开关已关闭")

    def set_enabled(self, enabled: bool) -> HotkeyCheckResult:
        """切换快捷截图总开关，关闭时立即释放全局快捷键。"""
        settings = self.settings_service.get_settings()
        settings.quick_capture_enabled = bool(enabled)
        self.settings_service.save_settings(settings)
        if not enabled and self.overlay.is_active:
            self.overlay.cancel()
        return self.apply_settings()

    def update_hotkey(self, new_shortcut: str) -> HotkeyCheckResult:
        """校验、检测冲突并更新自定义全局快捷键。"""
        settings = self.settings_service.get_settings()
        if settings.quick_capture_enabled:
            res = self.hotkey_manager.register(new_shortcut)
            if not res.ok:
                return res
            settings.quick_capture_hotkey = res.shortcut
            self.settings_service.save_settings(settings)
            return res

        # 若当前总开关关闭，仅检测冲突与格式合法性后保存，不立即注册
        probe = self.hotkey_manager.test_hotkey(new_shortcut)
        if not probe.ok:
            return probe
        settings.quick_capture_hotkey = probe.shortcut
        self.settings_service.save_settings(settings)
        return HotkeyCheckResult(
            ok=True,
            status=HotkeyStatus.DISABLED,
            shortcut=probe.shortcut,
            message=f"已保存快捷键 {probe.shortcut}（无冲突；开启快捷截图总开关后立即生效）",
        )

    def test_current_hotkey(self) -> HotkeyCheckResult:
        """测试当前配置的快捷键是否无冲突、是否已在后台生效。"""
        settings = self.settings_service.get_settings()
        shortcut = settings.quick_capture_hotkey or DEFAULT_CAPTURE_HOTKEY
        res = self.hotkey_manager.test_hotkey(shortcut)
        if res.ok and not settings.quick_capture_enabled:
            return HotkeyCheckResult(
                ok=True,
                status=HotkeyStatus.DISABLED,
                shortcut=res.shortcut,
                message=f"快捷键 {res.shortcut} 可用无冲突（当前总开关处于关闭状态，开启后即生效）",
            )
        return res

    def set_history_enabled(self, enabled: bool) -> None:
        """开关内存中识别历史记录（关闭时立即清空已缓存的历史文本）。"""
        settings = self.settings_service.get_settings()
        settings.quick_capture_history_enabled = bool(enabled)
        self.settings_service.save_settings(settings)
        if not enabled:
            self.clear_history()
        else:
            self.history_updated.emit()

    def clear_history(self) -> None:
        """清空内存中的识别历史摘要。"""
        self._history.clear()
        self._last_result_summary = None
        self.history_updated.emit()

    def trigger_capture(self) -> bool:
        """拉起全屏多显示器透明截图选择遮罩。"""
        if self._stopped:
            return False
        if self.overlay.is_active:
            return False

        # 若已有预览窗打开，先关闭释放旧的内存截图
        if self._preview_dialog is not None and self._preview_dialog.isVisible():
            self._preview_dialog.close()

        started = self.overlay.start()
        if started:
            logger.info("已启动快捷截图透明选区遮罩")
        return started

    def _on_overlay_cancelled(self) -> None:
        logger.info("用户取消了快捷截图选区（ESC）")
        self.capture_cancelled.emit()

    def _on_region_selected(self, rect: QRect) -> None:
        """用户完成框选：仅抓取该选区到内存 -> 立即显示预览窗 -> 后台运行本地 RapidOCR。"""
        cap = capture_region_in_memory(rect)
        if not cap.ok or cap.image_rgb is None:
            logger.warning("局部区域内存截图失败: {}", cap.error)
            QMessageBox.warning(
                None,
                "快捷截图提示",
                cap.error or "无法读取选中区域图像，请重试。",
            )
            return

        pixmap = rgb_array_to_qpixmap(cap.image_rgb)
        dlg = self._ensure_preview_dialog()
        dlg.show_loading(
            pixmap=pixmap,
            logical_rect=cap.logical_rect,
            pixel_size=(cap.pixel_width, cap.pixel_height),
            dpr=cap.dpr,
            screen_names=cap.screen_names,
        )
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

        # 在后台线程池运行本地 CPU RapidOCR，绝不阻塞 UI 线程
        self._active_request_seq += 1
        req_seq = self._active_request_seq
        image_rgb = cap.image_rgb

        def _run_ocr() -> ScreenshotOcrResult:
            return self.ocr_service.recognize_image(
                image_rgb=image_rgb,
                logical_rect=cap.logical_rect,
                dpr=cap.dpr,
                screen_names=cap.screen_names,
            )

        def _on_ocr_done(result: ScreenshotOcrResult) -> None:
            if self._stopped or req_seq != self._active_request_seq:
                return
            self._last_recognized_at = result.captured_at
            settings = self.settings_service.get_settings()
            if settings.quick_capture_history_enabled:
                self._last_result_summary = result
                self._history.insert(0, result)
                del self._history[self.MAX_IN_MEMORY_HISTORY :]
            else:
                self._last_result_summary = None
                self._history.clear()

            if self._preview_dialog is not None:
                self._preview_dialog.set_ocr_result(result)

            self.capture_completed.emit(result)
            self.history_updated.emit()

        def _on_ocr_err(err_msg: str) -> None:
            if self._stopped or req_seq != self._active_request_seq:
                return
            failed = ScreenshotOcrResult(
                ok=False,
                error=f"本地 OCR 执行异常：{err_msg}",
            )
            if self._preview_dialog is not None:
                self._preview_dialog.set_ocr_result(failed)
            self.capture_completed.emit(failed)

        run_in_background(
            _run_ocr,
            on_success=_on_ocr_done,
            on_error=_on_ocr_err,
            owner=self,
        )

    def _ensure_preview_dialog(self) -> CapturePreviewDialog:
        if self._preview_dialog is None:
            dlg = CapturePreviewDialog(None)
            dlg.reselect_requested.connect(self._on_reselect_requested)
            dlg.create_task_requested.connect(self._on_create_task_requested)
            dlg.ai_preview_requested.connect(self._on_ai_preview_requested)
            self._preview_dialog = dlg
        return self._preview_dialog

    def _on_reselect_requested(self) -> None:
        QTimer.singleShot(40, self.trigger_capture)

    def _on_ai_preview_requested(self, ocr_input: OcrTaskAnalysisInput) -> None:
        provider = self.get_reserved_ai_provider()
        response = provider.analyze_ocr_result(ocr_input)
        if self._preview_dialog is not None:
            self._preview_dialog.show_ai_reserved_response(response)

    def _on_create_task_requested(self, msg: StructuredChatMessage | None) -> None:
        """由用户主动点击触发，弹出预填充的 TaskDialog，必须经用户手动确认才创建任务。"""
        if self.task_service is None:
            QMessageBox.information(
                self._preview_dialog,
                "提示",
                "当前未绑定任务服务，无法创建任务。",
            )
            return

        parent_widget: QWidget | None = self._preview_dialog
        dlg = TaskDialog(task=None, parent=parent_widget)
        if msg is not None:
            first_line = msg.content.splitlines()[0].strip() if msg.content else ""
            dlg.title_input.setText(first_line[:60])
            desc_parts = [msg.content]
            if msg.timestamp:
                desc_parts.append(f"消息时间：{msg.timestamp}")
            if msg.is_low_confidence:
                desc_parts.append("（注意：该消息含低置信度 OCR 内容，请核对原文）")
            dlg.desc_input.setPlainText("\n".join(desc_parts))
            if msg.sender and msg.sender != "我":
                dlg.assigner_input.setText(msg.sender)
        elif self._preview_dialog and self._preview_dialog.ocr_result:
            raw = self._preview_dialog.ocr_result.raw_text.strip()
            dlg.title_input.setText(raw.splitlines()[0][:60] if raw else "")
            dlg.desc_input.setPlainText(raw)

        src_idx = dlg.source_combo.findData("wechat")
        if src_idx >= 0:
            dlg.source_combo.setCurrentIndex(src_idx)

        if dlg.exec() == TaskDialog.DialogCode.Accepted:
            payload = dlg.to_task_create()
            created = self.task_service.create_task(payload)
            if payload.create_sticky_note and self.note_manager is not None:
                self.note_manager.open_or_show_for_task(created.id)
            QMessageBox.information(
                self._preview_dialog,
                "任务已创建",
                f"已根据您的确认创建任务「{created.title}」。",
            )

    def shutdown(self) -> None:
        """安全退出：关闭遮罩、关闭预览并彻底注销全局快捷键。"""
        self._stopped = True
        self._active_request_seq += 1
        if self.overlay.is_active:
            self.overlay.cancel()
        if self._preview_dialog is not None:
            try:
                self._preview_dialog.close()
                self._preview_dialog.deleteLater()
            except Exception:  # noqa: BLE001
                pass
            self._preview_dialog = None
        self._history.clear()
        self._last_result_summary = None
        self.hotkey_manager.shutdown()
