"""Windows 聊天软件监控采集基础设施（第二阶段 2.1）。"""

from deskmind.collectors.models import (
    AdapterReadResult,
    AppMonitorSnapshot,
    ConnectionState,
    DesktopContext,
    HealthCheckResult,
    ProcessInfo,
    UIACapabilityLevel,
    UIACapabilityReport,
    UITreeInspection,
    UITreeNode,
    VisibleMessage,
    WindowInfo,
)

__all__ = [
    "AdapterReadResult",
    "AppMonitorSnapshot",
    "ConnectionState",
    "DesktopContext",
    "HealthCheckResult",
    "ProcessInfo",
    "UIACapabilityLevel",
    "UIACapabilityReport",
    "UITreeInspection",
    "UITreeNode",
    "VisibleMessage",
    "WindowInfo",
]
