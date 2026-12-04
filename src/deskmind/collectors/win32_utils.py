"""基于 pywin32 与 Win32 API 的目标进程和窗口只读检测工具。

严格隐私约束：
- 仅匹配白名单进程名与对应的顶层窗口句柄。
- 禁止扫描无关窗口、禁止读取进程内存、禁止注入 DLL。
"""

import ctypes
from ctypes import wintypes

import pywintypes
import win32api
import win32gui
import win32process

from deskmind.collectors.models import DesktopContext, ProcessInfo, WindowInfo

# Win32 常量
_TH32CS_SNAPPROCESS = 0x00000002
_UOI_NAME = 2
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
_ERROR_ACCESS_DENIED = 5

# 常见无意义系统辅助/阴影窗口类名
_NOISE_WINDOW_CLASSES: frozenset[str] = frozenset(
    {
        "IME",
        "MSCTFIME UI",
        "tooltips_class32",
        "DummyDWMListenerWindow",
        "CicMarshalWndClass",
        "GDI+ Hook Window Class",
        "OleMainThreadWndClass",
    }
)


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


def _get_user_object_name(handle: int) -> str:
    if not handle:
        return ""
    user32 = ctypes.windll.user32
    buf = ctypes.create_unicode_buffer(256)
    needed = wintypes.DWORD(0)
    ok = user32.GetUserObjectInformationW(
        ctypes.c_void_p(handle),
        _UOI_NAME,
        buf,
        ctypes.sizeof(buf),
        ctypes.byref(needed),
    )
    return buf.value if ok else ""


def get_desktop_context() -> DesktopContext:
    """读取当前进程所在的 Windows 会话、窗口站和桌面名称。"""
    kernel32 = ctypes.windll.kernel32
    user32 = ctypes.windll.user32

    session_id = wintypes.DWORD(0)
    pid = kernel32.GetCurrentProcessId()
    kernel32.ProcessIdToSessionId(pid, ctypes.byref(session_id))

    winsta_handle = user32.GetProcessWindowStation()
    desktop_handle = user32.GetThreadDesktop(kernel32.GetCurrentThreadId())
    winsta = _get_user_object_name(winsta_handle)
    desktop = _get_user_object_name(desktop_handle)

    is_default = desktop.lower() == "default"
    note = ""
    if not is_default and desktop:
        note = (
            f"当前运行在隔离桌面 ({desktop})，受 Windows 桌面隔离机制限制，"
            "无法枚举宿主 Default 桌面的聊天窗口；请在本机普通桌面环境下运行验证。"
        )
    return DesktopContext(
        session_id=int(session_id.value),
        window_station=winsta,
        desktop_name=desktop,
        is_default_desktop=is_default,
        note=note,
    )


def _query_process_image_path(pid: int) -> tuple[str, bool]:
    """仅以最小只读权限查询进程可执行路径（不请求内存读写权限）。"""
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        err = ctypes.get_last_error() or win32api.GetLastError()
        return ("", err == _ERROR_ACCESS_DENIED)
    try:
        buf_len = wintypes.DWORD(512)
        buf = ctypes.create_unicode_buffer(buf_len.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(buf_len)):
            return (buf.value, False)
        return ("", False)
    finally:
        kernel32.CloseHandle(handle)


def find_processes_by_names(target_names: set[str]) -> list[ProcessInfo]:
    """使用 Toolhelp32 快照仅查找白名单内的进程。"""
    normalized = {name.lower() for name in target_names}
    kernel32 = ctypes.windll.kernel32

    snapshot = kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if snapshot == _INVALID_HANDLE_VALUE:
        return []

    results: list[ProcessInfo] = []
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        ok = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            exe_name = entry.szExeFile
            lower_name = exe_name.lower()
            stem = lower_name[:-4] if lower_name.endswith(".exe") else lower_name
            if lower_name in normalized or stem in normalized:
                exe_path, denied = _query_process_image_path(int(entry.th32ProcessID))
                results.append(
                    ProcessInfo(
                        pid=int(entry.th32ProcessID),
                        name=exe_name,
                        parent_pid=int(entry.th32ParentProcessID),
                        exe_path=exe_path,
                        access_denied=denied,
                    )
                )
            ok = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)

    results.sort(key=lambda item: item.pid)
    return results


def is_window_alive(hwnd: int) -> bool:
    """判断窗口句柄是否仍然有效。"""
    try:
        return bool(hwnd and win32gui.IsWindow(hwnd))
    except pywintypes.error:
        return False


def get_window_info(hwnd: int, process_name: str = "") -> WindowInfo | None:
    """获取单个指定窗口句柄的元信息与可访问性初判。"""
    if not is_window_alive(hwnd):
        return None
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        title = win32gui.GetWindowText(hwnd) or ""
        class_name = win32gui.GetClassName(hwnd) or ""
        is_visible = bool(win32gui.IsWindowVisible(hwnd))
        is_minimized = bool(win32gui.IsIconic(hwnd))
        is_enabled = bool(win32gui.IsWindowEnabled(hwnd))
        rect = tuple(int(v) for v in win32gui.GetWindowRect(hwnd))
    except pywintypes.error:
        return None

    width = max(0, rect[2] - rect[0])
    height = max(0, rect[3] - rect[1])

    if is_minimized:
        accessible = False
        note = "窗口已最小化，请先还原窗口再执行 UIA 读取"
    elif not is_visible:
        accessible = False
        note = "窗口当前不可见（可能最小化至系统托盘），请打开主窗口"
    elif width < 120 or height < 80:
        accessible = False
        note = "窗口尺寸过小（辅助浮层或非主聊天窗口）"
    else:
        accessible = True
        note = "窗口可见，支持尝试 UIA 连接"

    return WindowInfo(
        hwnd=int(hwnd),
        pid=int(pid),
        process_name=process_name,
        title=title,
        class_name=class_name,
        is_visible=is_visible,
        is_minimized=is_minimized,
        is_enabled=is_enabled,
        rect=(rect[0], rect[1], rect[2], rect[3]),
        is_accessible=accessible,
        access_note=note,
    )


def find_top_level_windows_for_pids(
    pids: set[int],
    pid_to_name: dict[int, str] | None = None,
    include_hidden: bool = False,
    exclude_classes: set[str] | None = None,
) -> list[WindowInfo]:
    """仅枚举属于指定 PID 集合的顶层窗口，绝不访问无关窗口。"""
    if not pids:
        return []

    ignored_classes = set(_NOISE_WINDOW_CLASSES)
    if exclude_classes:
        ignored_classes.update(exclude_classes)

    pid_map = pid_to_name or {}
    collected: list[WindowInfo] = []

    def _callback(hwnd: int, _extra: object) -> bool:
        try:
            _, owner_pid = win32process.GetWindowThreadProcessId(hwnd)
        except pywintypes.error:
            return True

        if owner_pid not in pids:
            return True

        info = get_window_info(hwnd, process_name=pid_map.get(owner_pid, ""))
        if info is None:
            return True
        if info.class_name in ignored_classes:
            return True

        # 过滤完全无标题且无尺寸的内部隐藏消息窗口
        if not info.is_visible and not info.title.strip():
            return True
        if not include_hidden and not info.is_visible and not info.is_minimized:
            return True
        if info.is_visible and info.width < 40 and info.height < 40 and not info.title.strip():
            return True

        collected.append(info)
        return True

    try:
        win32gui.EnumWindows(_callback, None)
    except pywintypes.error:
        return []

    # 优先排序：可见可访问大窗 -> 最小化有标题窗 -> 其他
    collected.sort(
        key=lambda w: (
            0 if w.is_accessible else (1 if w.is_minimized else 2),
            0 if w.title.strip() else 1,
            -(w.width * w.height),
        )
    )
    return collected
