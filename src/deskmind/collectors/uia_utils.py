"""基于 pywinauto (Windows UI Automation) 的安全连接与控件树采样封装。

严格约束：
- 仅连接用户指定的单个窗口句柄 (hwnd)，绝不遍历整个桌面。
- 后台线程必须使用 com_thread_scope() 正确初始化/释放 COM。
- 严格跳过密码输入框与敏感凭证控件，不对任何控件执行点击/输入修改操作。
"""

from collections import Counter, deque
from collections.abc import Iterator
from contextlib import contextmanager
import time
from typing import Any

import pythoncom
import pywintypes
from pywinauto import Application

from deskmind.collectors.models import UITreeInspection, UITreeNode
from deskmind.collectors.win32_utils import is_window_alive

# COM 线程模式已切换错误码（允许在已初始化 STA/MTA 线程上安全继续）
_RPC_E_CHANGED_MODE = -2147417850


@contextmanager
def com_thread_scope() -> Iterator[None]:
    """确保工作线程内安全初始化与释放 Windows COM 环境。"""
    initialized = False
    try:
        pythoncom.CoInitialize()
        initialized = True
    except pywintypes.com_error as exc:
        if exc.hresult != _RPC_E_CHANGED_MODE:
            raise
    try:
        yield
    finally:
        if initialized:
            try:
                pythoncom.CoUninitialize()
            except Exception:  # noqa: BLE001
                pass


def connect_uia_window(hwnd: int, timeout_sec: float = 3.0) -> Any:
    """严格按单个窗口句柄建立 UIA 只读连接并返回顶层包装对象。"""
    if not is_window_alive(hwnd):
        raise RuntimeError(f"目标窗口 HWND={hwnd} 已关闭或无效")
    app = Application(backend="uia").connect(handle=hwnd, timeout=timeout_sec)
    return app.window(handle=hwnd).wrapper_object()


def _is_sensitive_control(wrapper: Any) -> bool:
    """判断是否为密码框等敏感控件，若为敏感控件则跳过文本读取。"""
    try:
        iface = getattr(wrapper, "iface_value", None)
        if iface is not None:
            # UIA IsPassword 属性通过 element_info 或 legacy/control 属性读取
            pass
        elem = getattr(wrapper, "element_info", None)
        if elem is not None:
            ctrl_type = str(getattr(elem, "control_type", "") or "")
            name = str(getattr(elem, "name", "") or "").lower()
            if ctrl_type == "Edit" and any(
                kw in name for kw in ("密码", "password", "验证码", "token", "密钥")
            ):
                return True
            raw_elem = getattr(elem, "element", None)
            if raw_elem is not None and bool(getattr(raw_elem, "CurrentIsPassword", False)):
                return True
    except Exception:  # noqa: BLE001
        return False
    return False


def _extract_rect(wrapper: Any) -> tuple[int, int, int, int]:
    try:
        rect = wrapper.rectangle()
        return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
    except Exception:  # noqa: BLE001
        return (0, 0, 0, 0)


def sample_uia_tree(
    wrapper: Any,
    hwnd: int,
    max_depth: int = 5,
    max_nodes: int = 200,
    timeout_sec: float = 4.0,
) -> UITreeInspection:
    """对目标窗口执行受限深度、节点数与超时保护的 UIA 控件树采样。"""
    deadline = time.monotonic() + timeout_sec
    queue: deque[tuple[Any, int]] = deque([(wrapper, 0)])
    nodes: list[UITreeNode] = []
    type_counter: Counter[str] = Counter()
    max_depth_seen = 0
    truncated = False

    while queue:
        if len(nodes) >= max_nodes or time.monotonic() > deadline:
            truncated = True
            break

        current, depth = queue.popleft()
        if _is_sensitive_control(current):
            continue

        try:
            elem = current.element_info
            ctrl_type = str(getattr(elem, "control_type", "") or "")
            raw_name = str(getattr(elem, "name", "") or "").strip()
            name = raw_name[:120]
            auto_id = str(getattr(elem, "automation_id", "") or "")
            cls_name = str(getattr(elem, "class_name", "") or "")
            rect = _extract_rect(current)
        except Exception:  # noqa: BLE001
            continue

        children: list[Any] = []
        if depth < max_depth:
            try:
                children = list(current.children())
            except Exception:  # noqa: BLE001
                children = []

        max_depth_seen = max(max_depth_seen, depth)
        if ctrl_type:
            type_counter[ctrl_type] += 1

        nodes.append(
            UITreeNode(
                depth=depth,
                control_type=ctrl_type,
                name=name,
                automation_id=auto_id,
                class_name=cls_name,
                rect=rect,
                child_count=len(children),
            )
        )

        for child in children:
            if len(nodes) + len(queue) >= max_nodes * 2:
                truncated = True
                break
            queue.append((child, depth + 1))

    return UITreeInspection(
        hwnd=hwnd,
        success=len(nodes) > 0,
        node_count=len(nodes),
        max_depth_reached=max_depth_seen,
        truncated=truncated,
        control_type_counts=dict(type_counter),
        sample_nodes=nodes,
    )
