"""多软件独立监控管理器：负责异步检测、单软件启停、隔离连接、增量监听与退避健康检查。"""

from collections.abc import Callable
import time
from typing import Any

from loguru import logger
from PySide6.QtCore import QObject, QTimer, Signal

from deskmind.collectors.adapters import (
    BaseChatAdapter,
    DingTalkAdapter,
    FeishuAdapter,
    QQAdapter,
    WeChatAdapter,
)
from deskmind.collectors.models import (
    AdapterReadResult,
    AppMonitorSnapshot,
    CaptureResult,
    ConnectionState,
    DesktopContext,
    IncrementalPollResult,
    UIACapabilityLevel,
    WeChatRoiConfig,
    WindowInfo,
)
from deskmind.collectors.win32_utils import get_desktop_context
from deskmind.core.events import AppEventBus
from deskmind.core.workers import run_in_background
from deskmind.services.settings_service import SettingsService
from deskmind.utils.datetime_utils import now_str

APP_ORDER: tuple[str, ...] = ("wechat", "qq", "dingtalk", "feishu")


class MonitorManager(QObject):
    """统一管理四个聊天软件适配器的独立生命周期，严禁在 UI 线程阻塞扫描。"""

    snapshot_updated = Signal(str, object)  # (app_key, AppMonitorSnapshot)
    read_test_completed = Signal(str, object)  # (app_key, AdapterReadResult)
    incremental_poll_completed = Signal(str, object)  # (app_key, IncrementalPollResult)
    error_occurred = Signal(str, str)  # (app_key, error_message)

    BASE_HEALTH_INTERVAL_SEC = 10.0
    BACKOFF_STEPS_SEC = (15.0, 30.0, 60.0)
    INCREMENTAL_POLL_INTERVAL_MS = 3000

    def __init__(
        self,
        settings_service: SettingsService,
        event_bus: AppEventBus | None = None,
        adapters: dict[str, BaseChatAdapter] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings_service = settings_service
        self.event_bus = event_bus
        self._desktop_context: DesktopContext = get_desktop_context()

        self._adapters: dict[str, BaseChatAdapter] = adapters or {
            "wechat": WeChatAdapter(),
            "qq": QQAdapter(),
            "dingtalk": DingTalkAdapter(),
            "feishu": FeishuAdapter(),
        }
        self._snapshots: dict[str, AppMonitorSnapshot] = {}
        self._busy_apps: set[str] = set()
        self._listening_apps: set[str] = set()
        self._next_health_check_at: dict[str, float] = {}
        self._shutdown_requested = False

        self._init_snapshots_from_settings()
        self._load_wechat_roi_from_settings()

        # 轻量健康检查节拍器（仅检查已启用且已连接的软件，受退避节流控制）
        self._health_timer = QTimer(self)
        self._health_timer.setInterval(5000)
        self._health_timer.timeout.connect(self._tick_health_checks)
        self._health_timer.start()

        # 微信增量监听低频节流定时器（仅用户手动点“开始监听”时才运行）
        self._listen_timer = QTimer(self)
        self._listen_timer.setInterval(self.INCREMENTAL_POLL_INTERVAL_MS)
        self._listen_timer.timeout.connect(self._tick_incremental_polls)

    @property
    def desktop_context(self) -> DesktopContext:
        return self._desktop_context

    def _init_snapshots_from_settings(self) -> None:
        settings = self.settings_service.get_settings()
        enabled_map = {
            "wechat": settings.monitor_wechat,
            "qq": settings.monitor_qq,
            "dingtalk": settings.monitor_dingtalk,
            "feishu": settings.monitor_feishu,
        }
        window_title_map = {
            "wechat": settings.monitor_wechat_window,
            "qq": settings.monitor_qq_window,
            "dingtalk": settings.monitor_dingtalk_window,
            "feishu": settings.monitor_feishu_window,
        }
        for key, adapter in self._adapters.items():
            self._snapshots[key] = AppMonitorSnapshot(
                app_key=key,
                app_name=adapter.app_name,
                enabled=enabled_map.get(key, False),
                selected_window_title=window_title_map.get(key, ""),
                status_message="等待检测",
            )
            self._next_health_check_at[key] = 0.0

    def _load_wechat_roi_from_settings(self) -> None:
        adapter = self._adapters.get("wechat")
        if not isinstance(adapter, WeChatAdapter):
            return
        raw = self.settings_service.get_settings().wechat_roi_json.strip()
        if not raw:
            return
        try:
            cfg = WeChatRoiConfig.model_validate_json(raw)
            adapter.set_roi_config(cfg)
        except Exception:  # noqa: BLE001
            logger.warning("读取微信 ROI 配置失败，已回退默认比例")

    def get_wechat_roi(self) -> WeChatRoiConfig:
        adapter = self._adapters.get("wechat")
        if isinstance(adapter, WeChatAdapter):
            return adapter.roi_config
        return WeChatRoiConfig()

    def update_wechat_roi(self, config: WeChatRoiConfig) -> None:
        """动态更新并持久化微信 ROI 配置。"""
        adapter = self._adapters.get("wechat")
        if isinstance(adapter, WeChatAdapter):
            adapter.set_roi_config(config)
        settings = self.settings_service.get_settings()
        settings.wechat_roi_json = config.model_dump_json()
        self.settings_service.save_settings(settings)

    def capture_wechat_preview_async(
        self,
        hwnd: int | None,
        on_success: Callable[[CaptureResult], None],
        on_error: Callable[[str], None],
        owner: QObject | None = None,
    ) -> None:
        """后台获取微信单窗口内存预览帧（绝不落盘、绝不截全屏）。"""
        adapter = self._adapters.get("wechat")
        if not isinstance(adapter, WeChatAdapter):
            on_error("微信适配器未初始化")
            return
        target = hwnd if hwnd is not None else self._snapshots["wechat"].selected_hwnd
        run_in_background(
            fn=lambda: adapter.capture_preview_frame(hwnd=target),
            on_success=on_success,
            on_error=on_error,
            owner=owner or self,
        )

    def get_snapshot(self, app_key: str) -> AppMonitorSnapshot:
        return self._snapshots[app_key].model_copy(deep=True)

    def get_all_snapshots(self) -> dict[str, AppMonitorSnapshot]:
        return {k: v.model_copy(deep=True) for k, v in self._snapshots.items()}

    def set_master_enabled(self, enabled: bool) -> None:
        """切换全局监控总开关；关闭总开关时安全停止全部监听并断开连接。"""
        settings = self.settings_service.get_settings()
        settings.monitor_enabled = enabled
        self.settings_service.save_settings(settings)
        if not enabled:
            for key in list(self._adapters.keys()):
                self.stop_listening(key, mark_paused=True)

    def set_app_enabled(self, app_key: str, enabled: bool) -> None:
        """独立启用或停用单个软件监控；停用时立即停止该软件监听并断开连接。"""
        if app_key not in self._adapters:
            return
        settings = self.settings_service.get_settings()
        setattr(settings, f"monitor_{app_key}", enabled)
        self.settings_service.save_settings(settings)

        snap = self._snapshots[app_key]
        snap.enabled = enabled
        if not enabled:
            self.stop_listening(app_key, mark_paused=True)
            return

        if snap.connection_state == ConnectionState.PAUSED:
            snap.connection_state = ConnectionState.DISCONNECTED
        snap.status_message = "已启用监控，可选择目标窗口并连接或开始监听"
        self.snapshot_updated.emit(app_key, snap.model_copy(deep=True))

    def set_target_window(
        self, app_key: str, hwnd: int | None, title_hint: str = ""
    ) -> None:
        """更新单个软件选中的目标窗口句柄并持久化标题偏好。"""
        if app_key not in self._adapters:
            return
        snap = self._snapshots[app_key]
        if snap.selected_hwnd != hwnd:
            adapter = self._adapters[app_key]
            if isinstance(adapter, WeChatAdapter):
                adapter.reset_incremental_state()
        snap.selected_hwnd = hwnd
        if title_hint:
            snap.selected_window_title = title_hint
            settings = self.settings_service.get_settings()
            setattr(settings, f"monitor_{app_key}_window", title_hint)
            self.settings_service.save_settings(settings)
        self.snapshot_updated.emit(app_key, snap.model_copy(deep=True))

    def refresh_all_async(self) -> None:
        """后台异步检测全部四个软件的进程和可选窗口（各软件互不阻塞）。"""
        for key in APP_ORDER:
            if key in self._adapters:
                self.refresh_app_async(key)

    def refresh_app_async(self, app_key: str) -> None:
        """后台检测单个软件的进程与顶层窗口。"""
        if self._shutdown_requested or app_key not in self._adapters:
            return
        if app_key in self._busy_apps:
            return
        self._busy_apps.add(app_key)
        adapter = self._adapters[app_key]

        def _work() -> dict[str, Any]:
            procs = adapter.detect_process()
            windows = adapter.find_windows(include_hidden=True) if procs else []
            return {
                "checked_at": now_str(),
                "processes": procs,
                "windows": windows,
            }

        def _done(result: dict[str, Any]) -> None:
            self._busy_apps.discard(app_key)
            if self._shutdown_requested:
                return
            self._apply_refresh_result(app_key, result)

        def _err(msg: str) -> None:
            self._busy_apps.discard(app_key)
            if self._shutdown_requested:
                return
            snap = self._snapshots[app_key]
            snap.last_checked_at = now_str()
            snap.status_message = f"检测异常：{msg}"
            self.snapshot_updated.emit(app_key, snap.model_copy(deep=True))
            self.error_occurred.emit(app_key, msg)

        run_in_background(_work, on_success=_done, on_error=_err, owner=self)

    def _apply_refresh_result(self, app_key: str, result: dict[str, Any]) -> None:
        snap = self._snapshots[app_key]
        adapter = self._adapters[app_key]
        procs = result["processes"]
        windows: list[WindowInfo] = result["windows"]

        snap.processes = procs
        snap.windows = windows
        snap.is_running = len(procs) > 0
        snap.last_checked_at = result["checked_at"]

        if not snap.is_running:
            self._listening_apps.discard(app_key)
            self._sync_listen_timer()
            adapter.disconnect()
            snap.selected_hwnd = None
            snap.is_listening = False
            snap.connection_state = (
                ConnectionState.PAUSED if not snap.enabled else ConnectionState.DISCONNECTED
            )
            snap.status_message = "未检测到运行进程"
        else:
            available_hwnds = {w.hwnd for w in windows}
            if snap.selected_hwnd not in available_hwnds:
                matched = self._pick_best_window(windows, snap.selected_window_title)
                snap.selected_hwnd = matched.hwnd if matched is not None else None
                if matched is not None and matched.title:
                    snap.selected_window_title = matched.title

            if adapter.connected_hwnd is not None and adapter.connected_hwnd not in available_hwnds:
                self._listening_apps.discard(app_key)
                self._sync_listen_timer()
                adapter.disconnect()
                snap.is_listening = False
                snap.connection_state = ConnectionState.DISCONNECTED

            if not windows:
                if not self._desktop_context.is_default_desktop:
                    snap.status_message = "进程运行中（隔离桌面无法跨桌面枚举宿主窗口）"
                else:
                    snap.status_message = "进程运行中（未发现打开的主窗口，可能隐藏在托盘）"
            elif snap.is_listening:
                snap.status_message = f"增量监听中 HWND={adapter.connected_hwnd}"
            elif snap.connection_state == ConnectionState.CONNECTED:
                snap.status_message = f"已连接目标窗口 HWND={adapter.connected_hwnd}"
            else:
                snap.status_message = f"运行中，检测到 {len(windows)} 个窗口"

        self.snapshot_updated.emit(app_key, snap.model_copy(deep=True))

    @staticmethod
    def _pick_best_window(
        windows: list[WindowInfo], preferred_title: str
    ) -> WindowInfo | None:
        if not windows:
            return None
        # 优先选择可见可访问窗口中匹配历史标题的窗口
        if preferred_title:
            for w in windows:
                if w.is_accessible and preferred_title in w.title:
                    return w
        for w in windows:
            if w.is_accessible:
                return w
        if preferred_title:
            for w in windows:
                if preferred_title in w.title:
                    return w
        return windows[0]

    def connect_app_async(self, app_key: str, hwnd: int | None = None) -> None:
        """后台连接单个软件的用户指定窗口（仅允许已启用软件连接）。"""
        if self._shutdown_requested or app_key not in self._adapters:
            return
        snap = self._snapshots[app_key]
        settings = self.settings_service.get_settings()

        if not settings.monitor_enabled:
            msg = "请先开启顶部「软件监控总开关」后再连接目标窗口"
            snap.status_message = msg
            self.snapshot_updated.emit(app_key, snap.model_copy(deep=True))
            self.error_occurred.emit(app_key, msg)
            return

        if not snap.enabled:
            msg = f"请先启用 {snap.app_name} 的独立监控开关后再连接"
            snap.status_message = msg
            self.snapshot_updated.emit(app_key, snap.model_copy(deep=True))
            self.error_occurred.emit(app_key, msg)
            return

        if app_key in self._busy_apps:
            return
        self._busy_apps.add(app_key)
        adapter = self._adapters[app_key]
        target_hwnd = hwnd if hwnd is not None else snap.selected_hwnd

        def _work() -> WindowInfo:
            return adapter.connect(hwnd=target_hwnd)

        def _done(win_info: WindowInfo) -> None:
            self._busy_apps.discard(app_key)
            if self._shutdown_requested:
                return
            snap.selected_hwnd = win_info.hwnd
            if win_info.title:
                snap.selected_window_title = win_info.title
            snap.connection_state = ConnectionState.CONNECTED
            snap.consecutive_failures = 0
            snap.last_checked_at = now_str()
            snap.status_message = f"已连接 HWND={win_info.hwnd}"
            self._next_health_check_at[app_key] = (
                time.monotonic() + self.BASE_HEALTH_INTERVAL_SEC
            )
            self.snapshot_updated.emit(app_key, snap.model_copy(deep=True))

        def _err(msg: str) -> None:
            self._busy_apps.discard(app_key)
            if self._shutdown_requested:
                return
            snap.connection_state = ConnectionState.FAILED
            snap.consecutive_failures += 1
            snap.last_checked_at = now_str()
            snap.status_message = f"连接失败：{msg}"
            self.snapshot_updated.emit(app_key, snap.model_copy(deep=True))
            self.error_occurred.emit(app_key, msg)

        run_in_background(_work, on_success=_done, on_error=_err, owner=self)

    def disconnect_app(self, app_key: str, paused: bool = False) -> None:
        """立即断开单个软件监控连接，不影响其他软件。"""
        if app_key not in self._adapters:
            return
        self._listening_apps.discard(app_key)
        self._sync_listen_timer()
        self._adapters[app_key].disconnect()
        snap = self._snapshots[app_key]
        snap.is_listening = False
        snap.connection_state = (
            ConnectionState.PAUSED
            if paused or not snap.enabled
            else ConnectionState.DISCONNECTED
        )
        snap.status_message = "已暂停监控" if paused else "已手动断开连接"
        snap.last_checked_at = now_str()
        self.snapshot_updated.emit(app_key, snap.model_copy(deep=True))

    def start_listening(self, app_key: str, hwnd: int | None = None) -> None:
        """启动指定软件的低频增量监听（首次轮询建立历史基线，后续仅上报新增消息）。"""
        if self._shutdown_requested or app_key not in self._adapters:
            return
        adapter = self._adapters[app_key]
        snap = self._snapshots[app_key]
        settings = self.settings_service.get_settings()

        if not isinstance(adapter, WeChatAdapter):
            msg = f"{snap.app_name} 当前仅支持单次 UIA 测试读取，增量 OCR 监听当前聚焦微信 PC"
            snap.status_message = msg
            self.snapshot_updated.emit(app_key, snap.model_copy(deep=True))
            return

        if not settings.monitor_enabled:
            msg = "请先开启顶部「软件监控总开关」后再开始监听"
            snap.status_message = msg
            self.snapshot_updated.emit(app_key, snap.model_copy(deep=True))
            self.error_occurred.emit(app_key, msg)
            return

        if not snap.enabled:
            msg = f"请先启用 {snap.app_name} 独立开关后再开始监听"
            snap.status_message = msg
            self.snapshot_updated.emit(app_key, snap.model_copy(deep=True))
            self.error_occurred.emit(app_key, msg)
            return

        if app_key in self._busy_apps:
            return
        self._busy_apps.add(app_key)
        target_hwnd = hwnd if hwnd is not None else snap.selected_hwnd

        def _work() -> tuple[WindowInfo, IncrementalPollResult]:
            if adapter.connected_hwnd is None or (
                target_hwnd is not None and adapter.connected_hwnd != target_hwnd
            ):
                win_info = adapter.connect(hwnd=target_hwnd)
            else:
                win_info = adapter.connected_window or adapter.connect(hwnd=target_hwnd)
            # 若从停止状态全新启动则重置历史基线；若从暂停恢复则保留既有基线
            if snap.connection_state != ConnectionState.PAUSED:
                adapter.reset_incremental_state()
            first_poll = adapter.poll_incremental_messages(limit=30)
            return (win_info, first_poll)

        def _done(payload: tuple[WindowInfo, IncrementalPollResult]) -> None:
            self._busy_apps.discard(app_key)
            if self._shutdown_requested:
                return
            win_info, poll_res = payload
            snap.selected_hwnd = win_info.hwnd
            if win_info.title:
                snap.selected_window_title = win_info.title
            snap.capture_channel = "printwindow_ocr"
            snap.last_checked_at = poll_res.checked_at or now_str()

            if poll_res.error:
                snap.is_listening = False
                snap.connection_state = ConnectionState.FAILED
                snap.status_message = f"启动监听失败：{poll_res.error}"
            else:
                snap.is_listening = True
                snap.connection_state = ConnectionState.LISTENING
                snap.uia_capability = UIACapabilityLevel.OCR_READY
                snap.status_message = poll_res.note or f"监听中 HWND={win_info.hwnd}"
                self._listening_apps.add(app_key)
                self._sync_listen_timer()

            self.snapshot_updated.emit(app_key, snap.model_copy(deep=True))
            self.incremental_poll_completed.emit(app_key, poll_res)

        def _err(msg: str) -> None:
            self._busy_apps.discard(app_key)
            if self._shutdown_requested:
                return
            snap.is_listening = False
            snap.connection_state = ConnectionState.FAILED
            snap.last_checked_at = now_str()
            snap.status_message = f"启动监听失败：{msg}"
            self.snapshot_updated.emit(app_key, snap.model_copy(deep=True))
            self.error_occurred.emit(app_key, msg)

        run_in_background(_work, on_success=_done, on_error=_err, owner=self)

    def pause_listening(self, app_key: str) -> None:
        """暂停增量监听（保留窗口连接与历史基线，随时可恢复）。"""
        if app_key not in self._adapters:
            return
        self._listening_apps.discard(app_key)
        self._sync_listen_timer()
        snap = self._snapshots[app_key]
        snap.is_listening = False
        snap.connection_state = ConnectionState.PAUSED
        snap.last_checked_at = now_str()
        snap.status_message = "监听已暂停（保留当前历史基线）"
        self.snapshot_updated.emit(app_key, snap.model_copy(deep=True))

    def stop_listening(self, app_key: str, mark_paused: bool = False) -> None:
        """彻底停止监听、清空历史基线并断开目标窗口。"""
        if app_key not in self._adapters:
            return
        self._listening_apps.discard(app_key)
        self._sync_listen_timer()
        adapter = self._adapters[app_key]
        adapter.disconnect()
        snap = self._snapshots[app_key]
        snap.is_listening = False
        snap.connection_state = (
            ConnectionState.PAUSED if mark_paused or not snap.enabled else ConnectionState.DISCONNECTED
        )
        snap.last_checked_at = now_str()
        snap.status_message = "已停用监控" if mark_paused else "已停止监听并断开窗口"
        self.snapshot_updated.emit(app_key, snap.model_copy(deep=True))

    def _sync_listen_timer(self) -> None:
        if self._listening_apps and not self._shutdown_requested:
            if not self._listen_timer.isActive():
                self._listen_timer.start()
        else:
            if self._listen_timer.isActive():
                self._listen_timer.stop()

    def _tick_incremental_polls(self) -> None:
        if self._shutdown_requested:
            return
        for app_key in list(self._listening_apps):
            if app_key in self._busy_apps:
                continue
            adapter = self._adapters.get(app_key)
            if not isinstance(adapter, WeChatAdapter):
                continue
            self._busy_apps.add(app_key)

            def _poll(ad: WeChatAdapter = adapter) -> IncrementalPollResult:
                return ad.poll_incremental_messages(limit=30)

            def _on_ok(res: IncrementalPollResult, key: str = app_key) -> None:
                self._busy_apps.discard(key)
                if self._shutdown_requested or key not in self._listening_apps:
                    return
                snap = self._snapshots[key]
                snap.last_checked_at = res.checked_at or now_str()
                if res.error:
                    snap.status_message = res.error
                    if res.capture_status == "invalid_window":
                        self._listening_apps.discard(key)
                        self._sync_listen_timer()
                        snap.is_listening = False
                        snap.connection_state = ConnectionState.DISCONNECTED
                elif res.new_messages:
                    snap.status_message = f"捕获 {len(res.new_messages)} 条新增消息"
                elif res.skipped_unchanged:
                    snap.status_message = "监听中（画面无变化，已跳过 OCR）"
                else:
                    snap.status_message = res.note or "监听中"
                self.snapshot_updated.emit(key, snap.model_copy(deep=True))
                self.incremental_poll_completed.emit(key, res)

            def _on_err(msg: str, key: str = app_key) -> None:
                self._busy_apps.discard(key)
                if self._shutdown_requested:
                    return
                snap = self._snapshots[key]
                snap.last_checked_at = now_str()
                snap.status_message = f"监听轮询异常：{msg}"
                self.snapshot_updated.emit(key, snap.model_copy(deep=True))

            run_in_background(_poll, on_success=_on_ok, on_error=_on_err, owner=self)

    def test_read_app_async(self, app_key: str, hwnd: int | None = None) -> None:
        """后台对单个软件指定窗口执行单次测试读取（微信自动支持 UIA + 局部 OCR 双通道）。"""
        if self._shutdown_requested or app_key not in self._adapters:
            return
        snap = self._snapshots[app_key]
        if app_key in self._busy_apps:
            return
        self._busy_apps.add(app_key)
        adapter = self._adapters[app_key]
        target_hwnd = hwnd if hwnd is not None else snap.selected_hwnd

        def _work() -> AdapterReadResult:
            auto_connected = False
            if adapter.connected_hwnd is None or (
                target_hwnd is not None and adapter.connected_hwnd != target_hwnd
            ):
                adapter.connect(hwnd=target_hwnd)
                auto_connected = True
            result = adapter.read_visible_messages(limit=25)
            if auto_connected and not snap.enabled:
                adapter.disconnect()
            return result

        def _done(result: AdapterReadResult) -> None:
            self._busy_apps.discard(app_key)
            if self._shutdown_requested:
                return
            snap.last_checked_at = result.checked_at or now_str()
            snap.uia_capability = result.capability.level
            snap.capture_channel = result.capture_channel
            if result.success:
                snap.status_message = (
                    f"读取完成：{result.capability.level.label}（可见消息 {len(result.messages)} 条，{result.elapsed_ms:.0f}ms）"
                )
                if adapter.connected_hwnd is not None and not snap.is_listening:
                    snap.connection_state = ConnectionState.CONNECTED
            else:
                snap.status_message = f"读取受限：{result.error}"
            self.snapshot_updated.emit(app_key, snap.model_copy(deep=True))
            self.read_test_completed.emit(app_key, result)

        def _err(msg: str) -> None:
            self._busy_apps.discard(app_key)
            if self._shutdown_requested:
                return
            snap.last_checked_at = now_str()
            snap.uia_capability = UIACapabilityLevel.INACCESSIBLE
            snap.status_message = f"读取测试失败：{msg}"
            fail_result = AdapterReadResult(
                app_key=app_key,
                app_name=snap.app_name,
                hwnd=target_hwnd,
                checked_at=snap.last_checked_at,
                success=False,
                error=msg,
            )
            self.snapshot_updated.emit(app_key, snap.model_copy(deep=True))
            self.read_test_completed.emit(app_key, fail_result)
            self.error_occurred.emit(app_key, msg)

        run_in_background(_work, on_success=_done, on_error=_err, owner=self)

    def _compute_next_backoff(self, failures: int) -> float:
        if failures <= 0:
            return self.BASE_HEALTH_INTERVAL_SEC
        idx = min(failures - 1, len(self.BACKOFF_STEPS_SEC) - 1)
        return self.BACKOFF_STEPS_SEC[idx]

    def _tick_health_checks(self) -> None:
        if self._shutdown_requested:
            return
        settings = self.settings_service.get_settings()
        if not settings.monitor_enabled:
            return

        now_mono = time.monotonic()
        for app_key, adapter in self._adapters.items():
            snap = self._snapshots[app_key]
            if not snap.enabled or snap.connection_state != ConnectionState.CONNECTED:
                continue
            if app_key in self._busy_apps or app_key in self._listening_apps:
                continue
            if now_mono < self._next_health_check_at.get(app_key, 0.0):
                continue

            self._busy_apps.add(app_key)

            def _check(ad: BaseChatAdapter = adapter) -> Any:
                return ad.health_check()

            def _on_ok(res: Any, key: str = app_key) -> None:
                self._busy_apps.discard(key)
                if self._shutdown_requested:
                    return
                s = self._snapshots[key]
                s.last_checked_at = res.checked_at
                s.is_running = res.process_running
                if res.healthy and res.connected:
                    s.consecutive_failures = 0
                    s.status_message = res.message
                else:
                    s.consecutive_failures += 1
                    s.connection_state = ConnectionState.DISCONNECTED
                    s.status_message = res.message
                delay = self._compute_next_backoff(s.consecutive_failures)
                self._next_health_check_at[key] = time.monotonic() + delay
                self.snapshot_updated.emit(key, s.model_copy(deep=True))

            def _on_err(msg: str, key: str = app_key) -> None:
                self._busy_apps.discard(key)
                if self._shutdown_requested:
                    return
                s = self._snapshots[key]
                s.consecutive_failures += 1
                s.status_message = f"健康检查异常：{msg}"
                delay = self._compute_next_backoff(s.consecutive_failures)
                self._next_health_check_at[key] = time.monotonic() + delay
                self.snapshot_updated.emit(key, s.model_copy(deep=True))

            run_in_background(_check, on_success=_on_ok, on_error=_on_err, owner=self)

    def shutdown(self) -> None:
        """程序退出时停止全部监听与健康检查并安全断开适配器。"""
        self._shutdown_requested = True
        self._health_timer.stop()
        self._listen_timer.stop()
        self._listening_apps.clear()
        for key, adapter in self._adapters.items():
            try:
                adapter.disconnect()
            except Exception:  # noqa: BLE001
                logger.exception(f"关闭适配器 [{key}] 时出错")
