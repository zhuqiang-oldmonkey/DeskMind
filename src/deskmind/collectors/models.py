"""监控诊断、适配器、动态 ROI 与 OCR 采集数据模型。"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class ConnectionState(str, Enum):
    """单个聊天软件监控连接状态。"""

    DISCONNECTED = "disconnected"
    CONNECTED = "connected"
    LISTENING = "listening"
    FAILED = "failed"
    PAUSED = "paused"

    @property
    def label(self) -> str:
        return {
            ConnectionState.DISCONNECTED: "未连接",
            ConnectionState.CONNECTED: "已连接",
            ConnectionState.LISTENING: "监听中",
            ConnectionState.FAILED: "连接失败",
            ConnectionState.PAUSED: "已暂停",
        }[self]


class UIACapabilityLevel(str, Enum):
    """读取通道与能力评估等级。"""

    UNTESTED = "untested"
    FULL = "full"
    PARTIAL = "partial"
    OCR_READY = "ocr_ready"
    NEEDS_OCR = "needs_ocr"
    INACCESSIBLE = "inaccessible"

    @property
    def label(self) -> str:
        return {
            UIACapabilityLevel.UNTESTED: "未检测",
            UIACapabilityLevel.FULL: "UIA 可完整读取",
            UIACapabilityLevel.PARTIAL: "UIA 部分可读",
            UIACapabilityLevel.OCR_READY: "局部窗口 OCR 就绪",
            UIACapabilityLevel.NEEDS_OCR: "建议 OCR 备用",
            UIACapabilityLevel.INACCESSIBLE: "窗口不可访问",
        }[self]


class MessageDirection(str, Enum):
    """聊天消息发送方向（不确定时必须返回 UNKNOWN）。"""

    INCOMING = "incoming"
    OUTGOING = "outgoing"
    UNKNOWN = "unknown"

    @property
    def label(self) -> str:
        return {
            MessageDirection.INCOMING: "他人",
            MessageDirection.OUTGOING: "自己",
            MessageDirection.UNKNOWN: "未知",
        }[self]


class CaptureStatus(str, Enum):
    """单窗口句柄画面捕获结果状态。"""

    OK = "ok"
    OK_OCCLUDED = "ok_occluded"
    MINIMIZED = "minimized"
    TRAY_HIDDEN = "tray_hidden"
    BLACK_FRAME = "black_frame"
    BLANK_FRAME = "blank_frame"
    INVALID_WINDOW = "invalid_window"
    FAILED = "failed"

    @property
    def label(self) -> str:
        return {
            CaptureStatus.OK: "捕获成功（正常显示）",
            CaptureStatus.OK_OCCLUDED: "捕获成功（窗口被遮挡）",
            CaptureStatus.MINIMIZED: "窗口已最小化",
            CaptureStatus.TRAY_HIDDEN: "窗口已隐藏至托盘",
            CaptureStatus.BLACK_FRAME: "捕获异常（黑屏帧，需评估 WGC）",
            CaptureStatus.BLANK_FRAME: "捕获异常（纯色空白帧）",
            CaptureStatus.INVALID_WINDOW: "窗口句柄无效或已关闭",
            CaptureStatus.FAILED: "捕获失败",
        }[self]


class WeChatRoiConfig(BaseModel):
    """微信动态可调 ROI 比例配置（归一化 0.0~1.0，支持主窗口与独立聊天窗）。"""

    layout_mode: str = Field(default="auto")  # auto | main | standalone
    # 主窗口模式（三栏：图标栏 + 会话栏 + 聊天区）
    main_left: float = Field(default=0.33, ge=0.0, le=0.85)
    main_right: float = Field(default=0.98, ge=0.15, le=1.0)
    main_top: float = Field(default=0.10, ge=0.0, le=0.80)
    main_bottom: float = Field(default=0.76, ge=0.20, le=1.0)
    # 独立聊天窗模式（单栏：无左侧会话栏）
    standalone_left: float = Field(default=0.02, ge=0.0, le=0.60)
    standalone_right: float = Field(default=0.98, ge=0.40, le=1.0)
    standalone_top: float = Field(default=0.10, ge=0.0, le=0.80)
    standalone_bottom: float = Field(default=0.76, ge=0.20, le=1.0)
    # 会话顶部标题条（用于读取当前群名/联系人，不混入消息正文）
    header_top: float = Field(default=0.01, ge=0.0, le=0.25)
    header_bottom: float = Field(default=0.10, ge=0.03, le=0.30)

    @model_validator(mode="after")
    def validate_bounds(self) -> "WeChatRoiConfig":
        if self.main_right <= self.main_left + 0.05:
            self.main_right = min(1.0, self.main_left + 0.25)
        if self.main_bottom <= self.main_top + 0.10:
            self.main_bottom = min(1.0, self.main_top + 0.30)
        if self.standalone_right <= self.standalone_left + 0.10:
            self.standalone_right = min(1.0, self.standalone_left + 0.40)
        if self.standalone_bottom <= self.standalone_top + 0.10:
            self.standalone_bottom = min(1.0, self.standalone_top + 0.30)
        if self.header_bottom <= self.header_top + 0.02:
            self.header_bottom = min(0.30, self.header_top + 0.08)
        return self

    def resolve_mode(self, window_title: str, width: int) -> str:
        """根据配置或窗口特征判定使用 main 还是 standalone 布局。"""
        if self.layout_mode in ("main", "standalone"):
            return self.layout_mode
        title = (window_title or "").strip()
        if title in ("微信", "WeChat", "Weixin") and width >= 680:
            return "main"
        if width >= 880:
            return "main"
        return "standalone"

    def message_ratios(self, resolved_mode: str) -> tuple[float, float, float, float]:
        """返回 (left, top, right, bottom) 归一化比例。"""
        if resolved_mode == "standalone":
            return (
                self.standalone_left,
                self.standalone_top,
                self.standalone_right,
                self.standalone_bottom,
            )
        return (self.main_left, self.main_top, self.main_right, self.main_bottom)

    def header_ratios(self, resolved_mode: str) -> tuple[float, float, float, float]:
        """返回顶部会话标题条 (left, top, right, bottom) 归一化比例。"""
        left, _top, right, _bottom = self.message_ratios(resolved_mode)
        return (left, self.header_top, right, min(self.header_bottom, _top))


@dataclass
class CaptureResult:
    """单窗口内存捕获结果（image 仅在内存传递，严禁落盘）。"""

    hwnd: int
    status: CaptureStatus
    method: str = "PrintWindow(PW_RENDERFULLCONTENT)"
    width: int = 0
    height: int = 0
    is_visible: bool = False
    is_minimized: bool = False
    is_occluded: bool = False
    mean_brightness: float = 0.0
    std_brightness: float = 0.0
    elapsed_ms: float = 0.0
    image_rgb: Any = None  # numpy.ndarray (H, W, 3) uint8 RGB，仅驻留内存
    message: str = ""
    extra_notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return (
            self.status in (CaptureStatus.OK, CaptureStatus.OK_OCCLUDED)
            and self.image_rgb is not None
        )


class DesktopContext(BaseModel):
    """当前 Windows 会话与桌面上下文（用于识别隔离桌面环境）。"""

    session_id: int = -1
    window_station: str = ""
    desktop_name: str = ""
    is_default_desktop: bool = True
    note: str = ""


class ProcessInfo(BaseModel):
    """目标软件进程信息（仅使用进程快照，不读取内存）。"""

    pid: int
    name: str
    parent_pid: int = 0
    exe_path: str = ""
    access_denied: bool = False


class WindowInfo(BaseModel):
    """目标软件顶层窗口信息。"""

    hwnd: int
    pid: int
    process_name: str
    title: str = ""
    class_name: str = ""
    is_visible: bool = False
    is_minimized: bool = False
    is_enabled: bool = True
    rect: tuple[int, int, int, int] = (0, 0, 0, 0)
    is_accessible: bool = False
    access_note: str = ""

    @property
    def width(self) -> int:
        return max(0, self.rect[2] - self.rect[0])

    @property
    def height(self) -> int:
        return max(0, self.rect[3] - self.rect[1])

    @property
    def display_label(self) -> str:
        title = self.title.strip() or f"未命名窗口 ({self.class_name or 'Window'})"
        suffix = ""
        if self.is_minimized:
            suffix = " [已最小化]"
        elif not self.is_visible:
            suffix = " [已隐藏]"
        return f"{title} [HWND:{self.hwnd}]{suffix}"


class UITreeNode(BaseModel):
    """UIA 控件树采样节点（仅结构摘要，不写入普通日志）。"""

    depth: int
    control_type: str = ""
    name: str = ""
    automation_id: str = ""
    class_name: str = ""
    rect: tuple[int, int, int, int] = (0, 0, 0, 0)
    child_count: int = 0


class UITreeInspection(BaseModel):
    """指定窗口的 UIA 控件树诊断结果。"""

    hwnd: int
    success: bool = False
    node_count: int = 0
    max_depth_reached: int = 0
    truncated: bool = False
    control_type_counts: dict[str, int] = Field(default_factory=dict)
    has_chat_list: bool = False
    has_message_area: bool = False
    sample_nodes: list[UITreeNode] = Field(default_factory=list)
    error: str = ""


class VisibleMessage(BaseModel):
    """在当前可见区域识别出的单条聊天消息（仅用于本地调试展示）。"""

    content: str
    sender: str | None = None
    timestamp: str | None = None
    direction: MessageDirection = MessageDirection.UNKNOWN
    source_control_type: str = ""
    confidence_note: str = ""
    ocr_score: float | None = None
    bbox: tuple[int, int, int, int] | None = None


class UIACapabilityReport(BaseModel):
    """单个软件目标窗口的可访问性与读取能力评估报告。"""

    can_connect: bool = False
    can_read_tree: bool = False
    can_identify_chat_list: bool = False
    can_identify_active_chat: bool = False
    can_read_message_text: bool = False
    can_identify_sender: bool = False
    can_identify_timestamp: bool = False
    can_distinguish_bubble: bool = False
    level: UIACapabilityLevel = UIACapabilityLevel.UNTESTED
    missing_fields: list[str] = Field(default_factory=list)
    needs_ocr_fallback: bool = False
    notes: list[str] = Field(default_factory=list)


class AdapterReadResult(BaseModel):
    """单次消息读取测试结果（仅本地展示，不持久化任务、不写完整消息日志）。"""

    app_key: str
    app_name: str
    hwnd: int | None = None
    window_title: str = ""
    conversation_title: str = ""
    capture_channel: str = "uia"  # uia | printwindow_ocr
    capture_status: str = ""
    elapsed_ms: float = 0.0
    checked_at: str = ""
    success: bool = False
    messages: list[VisibleMessage] = Field(default_factory=list)
    tree_summary: UITreeInspection | None = None
    capability: UIACapabilityReport = Field(default_factory=UIACapabilityReport)
    error: str = ""


class IncrementalPollResult(BaseModel):
    """低频增量监听的单次轮询产出（支持首次基线、跳过静止帧与顺序去重）。"""

    app_key: str
    hwnd: int
    checked_at: str
    conversation_title: str = ""
    skipped_unchanged: bool = False
    is_baseline: bool = False
    baseline_count: int = 0
    new_messages: list[VisibleMessage] = Field(default_factory=list)
    total_visible: int = 0
    capture_status: str = ""
    elapsed_ms: float = 0.0
    note: str = ""
    error: str = ""


class HealthCheckResult(BaseModel):
    """适配器健康检查结果。"""

    app_key: str
    checked_at: str
    process_running: bool = False
    window_alive: bool = False
    connected: bool = False
    healthy: bool = False
    message: str = ""


class AppMonitorSnapshot(BaseModel):
    """监控中心单软件卡片展示的实时状态快照。"""

    app_key: str
    app_name: str
    enabled: bool = False
    is_running: bool = False
    processes: list[ProcessInfo] = Field(default_factory=list)
    windows: list[WindowInfo] = Field(default_factory=list)
    selected_hwnd: int | None = None
    selected_window_title: str = ""
    connection_state: ConnectionState = ConnectionState.DISCONNECTED
    uia_capability: UIACapabilityLevel = UIACapabilityLevel.UNTESTED
    capture_channel: str = "uia"
    is_listening: bool = False
    last_checked_at: str = ""
    status_message: str = "未检测"
    consecutive_failures: int = 0
