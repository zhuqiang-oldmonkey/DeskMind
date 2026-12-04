"""微信 PC 监控适配器（UIA 通道 + 微信 4.x 单窗口局部 RapidOCR 双通道）。

隐私与合规边界：
- 仅捕获用户指定的单个微信窗口句柄 (HWND)，禁止全屏截图兜底；
- 图像全程在内存处理、绝不落盘；
- 普通日志绝不记录聊天正文；
- 保留 3.x UIA 通道，4.x UIA 受限时自动切入单窗口局部 OCR 通道。
"""

import time

from loguru import logger

from deskmind.collectors.adapters.base_adapter import BaseChatAdapter
from deskmind.collectors.dedup import FrameChangeDetector, IncrementalMessageTracker
from deskmind.collectors.models import (
    AdapterReadResult,
    CaptureResult,
    CaptureStatus,
    IncrementalPollResult,
    MessageDirection,
    UIACapabilityLevel,
    UIACapabilityReport,
    UITreeInspection,
    WeChatRoiConfig,
    WindowInfo,
)
from deskmind.collectors.ocr_engine import LocalOcrEngine, get_local_ocr_engine
from deskmind.collectors.wechat_ocr_parser import parse_wechat_message_roi
from deskmind.collectors.win32_utils import get_window_info
from deskmind.collectors.window_capture import (
    capture_window_printwindow,
    crop_normalized_roi,
)
from deskmind.utils.datetime_utils import now_str


class WeChatAdapter(BaseChatAdapter):
    """微信 PC 桌面端只读监控适配器（支持 UIA 与单窗口局部 OCR 增量采集）。"""

    app_key = "wechat"
    app_name = "微信 PC"
    primary_process_names = {"Weixin.exe", "WeChat.exe"}
    auxiliary_process_names = {"WeChatAppEx.exe"}
    preferred_window_classes = {
        "WeChatMainWndForPC",
        "ChatWnd",
    }
    excluded_window_classes = {
        "TrayNotifyWnd",
        "ShadowWnd",
        "ImagePreviewWnd",
        "ContactProfileWnd",
    }
    chat_list_keywords = ("会话", "聊天列表", "session", "conversation", "联系人")
    message_area_keywords = ("消息", "message", "msg_list", "chat_message")
    extra_ui_noise = frozenset(
        {"微信", "Weixin", "WeChat", "折叠的群聊", "订阅号消息", "文件传输助手"}
    )

    def __init__(
        self,
        roi_config: WeChatRoiConfig | None = None,
        ocr_engine: LocalOcrEngine | None = None,
    ) -> None:
        super().__init__()
        self._roi_config = roi_config or WeChatRoiConfig()
        self._ocr_engine = ocr_engine or get_local_ocr_engine()
        self._frame_detector = FrameChangeDetector()
        self._dedup_tracker = IncrementalMessageTracker()

    @property
    def roi_config(self) -> WeChatRoiConfig:
        return self._roi_config.model_copy(deep=True)

    def set_roi_config(self, config: WeChatRoiConfig) -> None:
        """动态更新微信局部区域裁剪配置（立即重置静止帧缓存以便生效）。"""
        self._roi_config = config.model_copy(deep=True)
        self._frame_detector.reset()

    def reset_incremental_state(self) -> None:
        """重置历史基线与帧变化缓存（开始/停止监听或切换目标窗口时调用）。"""
        self._frame_detector.reset()
        self._dedup_tracker.reset()

    def disconnect(self) -> None:
        super().disconnect()
        self.reset_incremental_state()

    def _is_preferred_window(self, window: WindowInfo) -> bool:
        if window.class_name in self.preferred_window_classes:
            return True
        if window.class_name.startswith("Qt") and "QWindow" in window.class_name:
            return bool(window.title.strip())
        return False

    def capture_preview_frame(self, hwnd: int | None = None) -> CaptureResult:
        """获取单帧内存画面用于监控中心 ROI 可视化预览（绝不落盘、绝不截全屏）。"""
        target = hwnd if hwnd is not None else self._connected_hwnd
        if target is None:
            return CaptureResult(
                hwnd=0,
                status=CaptureStatus.INVALID_WINDOW,
                message="尚未选择目标微信窗口",
            )
        return capture_window_printwindow(target, check_occlusion=True)

    def read_visible_messages(
        self,
        limit: int = 30,
        max_depth: int = 6,
        max_nodes: int = 260,
        allow_ocr_fallback: bool = True,
    ) -> AdapterReadResult:
        """双通道读取：优先尝试 UIA（兼容 3.x），当 UIA 无法读出消息时自动走单窗口局部 OCR。"""
        start = time.monotonic()
        uia_result = super().read_visible_messages(
            limit=limit, max_depth=max_depth, max_nodes=max_nodes
        )

        # 若 UIA 已成功读到消息，或关闭 OCR 降级，或尚未连接窗口，则直接返回 UIA 结果
        if (
            not allow_ocr_fallback
            or self._connected_hwnd is None
            or (uia_result.success and len(uia_result.messages) > 0)
        ):
            uia_result.elapsed_ms = round((time.monotonic() - start) * 1000.0, 1)
            return uia_result

        return self._read_via_printwindow_ocr(
            hwnd=self._connected_hwnd,
            window_title=uia_result.window_title,
            uia_tree=uia_result.tree_summary,
            limit=limit,
            start_ts=start,
        )

    def poll_incremental_messages(self, limit: int = 30) -> IncrementalPollResult:
        """低频增量监听核心入口：静止帧跳过 OCR + 首次历史基线 + 顺序感知去重。"""
        checked_at = now_str()
        start = time.monotonic()
        if self._connected_hwnd is None or self._connected_window is None:
            return IncrementalPollResult(
                app_key=self.app_key,
                hwnd=0,
                checked_at=checked_at,
                error="微信尚未连接目标窗口",
            )

        hwnd = self._connected_hwnd
        win_info = get_window_info(hwnd, self._connected_window.process_name)
        if win_info is None:
            self.disconnect()
            return IncrementalPollResult(
                app_key=self.app_key,
                hwnd=hwnd,
                checked_at=checked_at,
                capture_status=CaptureStatus.INVALID_WINDOW.value,
                error="微信目标窗口已关闭，已停止监听",
            )

        cap = capture_window_printwindow(hwnd, check_occlusion=True)
        if not cap.ok or cap.image_rgb is None:
            return IncrementalPollResult(
                app_key=self.app_key,
                hwnd=hwnd,
                checked_at=checked_at,
                capture_status=cap.status.value,
                elapsed_ms=round((time.monotonic() - start) * 1000.0, 1),
                error=cap.message,
            )

        mode = self._roi_config.resolve_mode(win_info.title, cap.width)
        msg_roi, _ = crop_normalized_roi(
            cap.image_rgb, self._roi_config.message_ratios(mode)
        )
        hdr_roi, _ = crop_normalized_roi(
            cap.image_rgb, self._roi_config.header_ratios(mode)
        )

        # 画面变化检测：静止画面直接跳过 OCR
        changed, diff_score = self._frame_detector.has_changed(msg_roi)
        if not changed and self._dedup_tracker.baseline_ready:
            return IncrementalPollResult(
                app_key=self.app_key,
                hwnd=hwnd,
                checked_at=checked_at,
                skipped_unchanged=True,
                capture_status=cap.status.value,
                elapsed_ms=round((time.monotonic() - start) * 1000.0, 1),
                note=f"聊天区画面无变化（像素差 {diff_score:.2f}），已跳过 OCR",
            )

        hdr_boxes = self._ocr_engine.recognize(hdr_roi, min_score=0.55)
        msg_boxes = self._ocr_engine.recognize(msg_roi, min_score=0.50)
        conv_title, visible_messages = parse_wechat_message_roi(
            message_roi_rgb=msg_roi,
            boxes=msg_boxes,
            header_boxes=hdr_boxes,
            limit=limit,
        )
        dedup = self._dedup_tracker.update(
            visible_messages, conversation_key=conv_title or win_info.title
        )
        elapsed_ms = round((time.monotonic() - start) * 1000.0, 1)

        # 隐私保护：普通日志绝不输出任何聊天正文或发送人
        logger.info(
            f"[wechat] 增量采集完成: HWND={hwnd}, status={cap.status.value}, "
            f"visible={len(visible_messages)}, new={len(dedup.new_messages)}, "
            f"baseline={dedup.is_baseline}, elapsed={elapsed_ms}ms"
        )
        return IncrementalPollResult(
            app_key=self.app_key,
            hwnd=hwnd,
            checked_at=checked_at,
            conversation_title=conv_title or win_info.title,
            skipped_unchanged=False,
            is_baseline=dedup.is_baseline,
            baseline_count=dedup.baseline_count,
            new_messages=dedup.new_messages,
            total_visible=len(visible_messages),
            capture_status=cap.status.value,
            elapsed_ms=elapsed_ms,
            note=dedup.note,
        )

    def _read_via_printwindow_ocr(
        self,
        hwnd: int,
        window_title: str,
        uia_tree: UITreeInspection | None,
        limit: int,
        start_ts: float,
    ) -> AdapterReadResult:
        checked_at = now_str()
        cap = capture_window_printwindow(hwnd, check_occlusion=True)
        if not cap.ok or cap.image_rgb is None:
            notes = [
                f"UIA 仅采样到 {uia_tree.node_count if uia_tree else 0} 个节点，自动降级至单窗口局部 OCR 通道。",
                cap.message,
            ]
            if cap.status == CaptureStatus.BLACK_FRAME:
                notes.append("检测到黑屏帧：后续应为当前环境切换 Windows Graphics Capture (WGC) 单窗口方案，严禁使用全屏截图兜底。")
            return AdapterReadResult(
                app_key=self.app_key,
                app_name=self.app_name,
                hwnd=hwnd,
                window_title=window_title,
                capture_channel="printwindow_ocr",
                capture_status=cap.status.value,
                elapsed_ms=round((time.monotonic() - start_ts) * 1000.0, 1),
                checked_at=checked_at,
                success=False,
                tree_summary=uia_tree,
                capability=UIACapabilityReport(
                    can_connect=True,
                    can_read_tree=bool(uia_tree and uia_tree.node_count > 1),
                    level=UIACapabilityLevel.NEEDS_OCR,
                    missing_fields=["消息正文", "发送人", "消息时间"],
                    needs_ocr_fallback=True,
                    notes=notes,
                ),
                error=cap.message,
            )

        mode = self._roi_config.resolve_mode(window_title, cap.width)
        msg_roi, _ = crop_normalized_roi(
            cap.image_rgb, self._roi_config.message_ratios(mode)
        )
        hdr_roi, _ = crop_normalized_roi(
            cap.image_rgb, self._roi_config.header_ratios(mode)
        )

        hdr_boxes = self._ocr_engine.recognize(hdr_roi, min_score=0.55)
        msg_boxes = self._ocr_engine.recognize(msg_roi, min_score=0.50)
        conv_title, messages = parse_wechat_message_roi(
            message_roi_rgb=msg_roi,
            boxes=msg_boxes,
            header_boxes=hdr_boxes,
            limit=limit,
        )

        has_messages = len(messages) > 0
        has_sender = any(bool(m.sender) for m in messages)
        has_timestamp = any(bool(m.timestamp) for m in messages)
        has_direction = any(m.direction != MessageDirection.UNKNOWN for m in messages)

        missing: list[str] = []
        if not has_messages:
            missing.append("消息正文")
        if not has_sender:
            missing.append("发送人")
        if not has_timestamp:
            missing.append("消息时间")

        notes = [
            f"通道：单窗口 PrintWindow(PW_RENDERFULLCONTENT) + 局部 RapidOCR（布局：{mode}，状态：{cap.status.label}）。",
            f"图片全程在内存完成，未写入磁盘；原始 OCR 文本框 {len(msg_boxes)} 个，合并消息 {len(messages)} 条。",
        ]
        if uia_tree is not None:
            notes.append(
                f"UIA 原始探测仅返回 {uia_tree.node_count} 个节点，已自动通过局部 OCR 通道补齐。"
            )
        if not has_messages:
            notes.append("当前 ROI 区域未识别到消息文字，可在「调整 ROI」中查看实时框选区域是否准确覆盖聊天区。")

        level = (
            UIACapabilityLevel.OCR_READY if has_messages else UIACapabilityLevel.NEEDS_OCR
        )
        elapsed_ms = round((time.monotonic() - start_ts) * 1000.0, 1)

        logger.info(
            f"[wechat] 局部 OCR 读取测试完成: HWND={hwnd}, mode={mode}, "
            f"status={cap.status.value}, ocr_boxes={len(msg_boxes)}, "
            f"messages={len(messages)}, elapsed={elapsed_ms}ms"
        )
        return AdapterReadResult(
            app_key=self.app_key,
            app_name=self.app_name,
            hwnd=hwnd,
            window_title=window_title,
            conversation_title=conv_title or window_title,
            capture_channel="printwindow_ocr",
            capture_status=cap.status.value,
            elapsed_ms=elapsed_ms,
            checked_at=checked_at,
            success=True,
            messages=messages,
            tree_summary=uia_tree,
            capability=UIACapabilityReport(
                can_connect=True,
                can_read_tree=bool(uia_tree and uia_tree.node_count > 1),
                can_identify_chat_list=False,
                can_identify_active_chat=bool(conv_title) or has_messages,
                can_read_message_text=has_messages,
                can_identify_sender=has_sender,
                can_identify_timestamp=has_timestamp,
                can_distinguish_bubble=has_direction,
                level=level,
                missing_fields=missing,
                needs_ocr_fallback=True,
                notes=notes,
            ),
        )

    def _client_specific_notes(
        self,
        win_info: WindowInfo,
        inspection: UITreeInspection,
        has_msg_area: bool,
    ) -> list[str]:
        notes: list[str] = []
        if win_info.process_name.lower() == "weixin.exe" and (
            inspection.node_count <= 5 or not has_msg_area
        ):
            notes.append(
                "检测到微信 PC 4.x (Weixin.exe / Qt 架构)，UIA 未暴露消息列表，已启用单窗口局部 RapidOCR 通道。"
            )
        return notes
