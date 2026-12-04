"""Windows 全局快捷键管理器（基于 Win32 RegisterHotKey + Qt NativeEventFilter）。

核心保障：
- 默认快捷键 Ctrl+Alt+Q，支持用户自定义与标准化展示。
- 仅使用 Win32 RegisterHotKey（带 MOD_NOREPEAT），不安装全局键盘钩子，不抢占其他应用正常输入。
- 禁止注册裸字符键或仅 Shift+字符键，防止误劫持普通打字输入。
- 支持冲突检测（识别 ERROR_HOTKEY_ALREADY_REGISTERED=1409）。
- 使用独立隐藏原生 HWND 接收 WM_HOTKEY，主窗口隐藏到托盘后台运行时仍可正常触发。
- 程序退出或关闭开关时自动调用 UnregisterHotKey 释放系统快捷键资源。
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from enum import Enum
import sys
from typing import Any

from loguru import logger
from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Qt, Signal
from PySide6.QtWidgets import QApplication, QWidget

DEFAULT_CAPTURE_HOTKEY = "Ctrl+Alt+Q"

# Win32 常量
WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
ERROR_HOTKEY_ALREADY_REGISTERED = 1409

_MODIFIER_ALIASES: dict[str, tuple[str, int]] = {
    "ctrl": ("Ctrl", MOD_CONTROL),
    "control": ("Ctrl", MOD_CONTROL),
    "alt": ("Alt", MOD_ALT),
    "shift": ("Shift", MOD_SHIFT),
    "win": ("Win", MOD_WIN),
    "meta": ("Win", MOD_WIN),
    "super": ("Win", MOD_WIN),
}

_MODIFIER_ORDER = ("Ctrl", "Alt", "Shift", "Win")

_SPECIAL_VK_MAP: dict[str, tuple[str, int]] = {
    "space": ("Space", 0x20),
    "tab": ("Tab", 0x09),
    "enter": ("Enter", 0x0D),
    "return": ("Enter", 0x0D),
    "backspace": ("Backspace", 0x08),
    "insert": ("Insert", 0x2D),
    "ins": ("Insert", 0x2D),
    "delete": ("Delete", 0x2E),
    "del": ("Delete", 0x2E),
    "home": ("Home", 0x24),
    "end": ("End", 0x23),
    "pageup": ("PageUp", 0x21),
    "pgup": ("PageUp", 0x21),
    "pagedown": ("PageDown", 0x22),
    "pgdn": ("PageDown", 0x22),
    "up": ("Up", 0x26),
    "down": ("Down", 0x28),
    "left": ("Left", 0x25),
    "right": ("Right", 0x27),
    "printscreen": ("PrintScreen", 0x2C),
    "prtsc": ("PrintScreen", 0x2C),
    "`": ("`", 0xC0),
    "-": ("-", 0xBD),
    "=": ("=", 0xBB),
    "[": ("[", 0xDB),
    "]": ("]", 0xDD),
    "\\": ("\\", 0xDC),
    ";": (";", 0xBA),
    "'": ("'", 0xDE),
    ",": (",", 0xBC),
    ".": (".", 0xBE),
    "/": ("/", 0xBF),
}

# 补充 F1 - F12
for _f_idx in range(1, 13):
    _SPECIAL_VK_MAP[f"f{_f_idx}"] = (f"F{_f_idx}", 0x70 + _f_idx - 1)


class HotkeyStatus(str, Enum):
    """全局快捷键当前注册状态。"""

    DISABLED = "disabled"
    ACTIVE = "active"
    CONFLICT = "conflict"
    INVALID = "invalid"
    UNSUPPORTED = "unsupported"
    ERROR = "error"

    @property
    def label(self) -> str:
        return {
            HotkeyStatus.DISABLED: "已关闭",
            HotkeyStatus.ACTIVE: "已生效",
            HotkeyStatus.CONFLICT: "快捷键冲突",
            HotkeyStatus.INVALID: "格式无效",
            HotkeyStatus.UNSUPPORTED: "当前系统不支持",
            HotkeyStatus.ERROR: "注册失败",
        }[self]


@dataclass(frozen=True)
class ParsedHotkey:
    """解析并标准化后的全局快捷键定义。"""

    display: str
    modifiers: int
    vk: int
    key_name: str
    is_function_key: bool


@dataclass(frozen=True)
class HotkeyCheckResult:
    """快捷键注册或冲突检测结果。"""

    ok: bool
    status: HotkeyStatus
    shortcut: str
    message: str
    error_code: int = 0


def parse_hotkey_string(raw: str) -> tuple[ParsedHotkey | None, str]:
    """解析快捷键字符串（如 'Ctrl+Alt+Q'），校验安全性防止抢占正常输入。"""
    text = (raw or "").strip()
    if not text:
        return None, "快捷键不能为空"

    parts = [p.strip() for p in text.replace("＋", "+").split("+") if p.strip()]
    if not parts:
        return None, "快捷键格式无效"

    mod_names: set[str] = set()
    mod_mask = 0
    key_token: str | None = None

    for part in parts:
        low = part.lower()
        if low in _MODIFIER_ALIASES:
            canon, bit = _MODIFIER_ALIASES[low]
            mod_names.add(canon)
            mod_mask |= bit
        else:
            if key_token is not None:
                return None, f"快捷键只能包含一个主键，发现多个按键：{key_token} / {part}"
            key_token = part

    if key_token is None:
        return None, "快捷键必须包含一个主键（例如 Q、A 或 F2）"

    low_key = key_token.lower()
    is_fn_key = False
    if len(key_token) == 1 and key_token.isascii() and key_token.isalnum():
        canon_key = key_token.upper()
        vk = ord(canon_key)
    elif low_key in _SPECIAL_VK_MAP:
        canon_key, vk = _SPECIAL_VK_MAP[low_key]
        is_fn_key = low_key.startswith("f") and low_key[1:].isdigit()
    else:
        return None, f"不支持的按键：{key_token}"

    # 安全性校验：非功能键必须至少搭配 Ctrl / Alt / Win 之一，禁止裸键或仅 Shift+字符键抢占正常输入
    has_safe_modifier = bool(mod_mask & (MOD_CONTROL | MOD_ALT | MOD_WIN))
    if not is_fn_key and not has_safe_modifier:
        return (
            None,
            "为避免抢占其他软件的正常输入，普通按键必须至少包含 Ctrl、Alt 或 Win 修饰键",
        )

    ordered_mods = [m for m in _MODIFIER_ORDER if m in mod_names]
    display = "+".join([*ordered_mods, canon_key])
    return (
        ParsedHotkey(
            display=display,
            modifiers=mod_mask,
            vk=vk,
            key_name=canon_key,
            is_function_key=is_fn_key,
        ),
        "",
    )


def qt_key_event_to_hotkey_string(key: int, modifiers: Qt.KeyboardModifier) -> str | None:
    """将 Qt 键盘事件转换为标准快捷键字符串（忽略纯修饰键按下）。"""
    modifier_keys = {
        Qt.Key.Key_Control,
        Qt.Key.Key_Shift,
        Qt.Key.Key_Alt,
        Qt.Key.Key_Meta,
        Qt.Key.Key_AltGr,
        Qt.Key.Key_CapsLock,
        Qt.Key.Key_NumLock,
        Qt.Key.Key_ScrollLock,
        Qt.Key.Key_Escape,
        Qt.Key.Key_unknown,
    }
    if key in modifier_keys:
        return None

    parts: list[str] = []
    if modifiers & Qt.KeyboardModifier.ControlModifier:
        parts.append("Ctrl")
    if modifiers & Qt.KeyboardModifier.AltModifier:
        parts.append("Alt")
    if modifiers & Qt.KeyboardModifier.ShiftModifier:
        parts.append("Shift")
    if modifiers & Qt.KeyboardModifier.MetaModifier:
        parts.append("Win")

    key_name = _qt_key_to_name(key)
    if not key_name:
        return None
    parts.append(key_name)
    return "+".join(parts)


def _qt_key_to_name(key: int) -> str | None:
    if Qt.Key.Key_A <= key <= Qt.Key.Key_Z:
        return chr(ord("A") + (int(key) - int(Qt.Key.Key_A)))
    if Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
        return chr(ord("0") + (int(key) - int(Qt.Key.Key_0)))
    if Qt.Key.Key_F1 <= key <= Qt.Key.Key_F12:
        return f"F{int(key) - int(Qt.Key.Key_F1) + 1}"

    special_qt_map: dict[int, str] = {
        int(Qt.Key.Key_Space): "Space",
        int(Qt.Key.Key_Tab): "Tab",
        int(Qt.Key.Key_Return): "Enter",
        int(Qt.Key.Key_Enter): "Enter",
        int(Qt.Key.Key_Backspace): "Backspace",
        int(Qt.Key.Key_Insert): "Insert",
        int(Qt.Key.Key_Delete): "Delete",
        int(Qt.Key.Key_Home): "Home",
        int(Qt.Key.Key_End): "End",
        int(Qt.Key.Key_PageUp): "PageUp",
        int(Qt.Key.Key_PageDown): "PageDown",
        int(Qt.Key.Key_Up): "Up",
        int(Qt.Key.Key_Down): "Down",
        int(Qt.Key.Key_Left): "Left",
        int(Qt.Key.Key_Right): "Right",
        int(Qt.Key.Key_Print): "PrintScreen",
        int(Qt.Key.Key_QuoteLeft): "`",
        int(Qt.Key.Key_Minus): "-",
        int(Qt.Key.Key_Equal): "=",
        int(Qt.Key.Key_BracketLeft): "[",
        int(Qt.Key.Key_BracketRight): "]",
        int(Qt.Key.Key_Backslash): "\\",
        int(Qt.Key.Key_Semicolon): ";",
        int(Qt.Key.Key_Apostrophe): "'",
        int(Qt.Key.Key_Comma): ",",
        int(Qt.Key.Key_Period): ".",
        int(Qt.Key.Key_Slash): "/",
    }
    return special_qt_map.get(int(key))


class _Win32HotkeyEventFilter(QAbstractNativeEventFilter):
    """拦截发往 DeskMind 隐藏原生窗口的 WM_HOTKEY 消息。"""

    def __init__(self, target_hwnd: int, hotkey_id: int, callback: Any) -> None:
        super().__init__()
        self._target_hwnd = target_hwnd
        self._hotkey_id = hotkey_id
        self._callback = callback

    def nativeEventFilter(self, event_type: Any, message: Any) -> tuple[bool, int]:
        if event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = wintypes.MSG.from_address(int(message))
                if (
                    msg.message == WM_HOTKEY
                    and int(msg.wParam) == self._hotkey_id
                    and (self._target_hwnd == 0 or int(msg.hWnd or 0) == self._target_hwnd)
                ):
                    self._callback()
                    return True, 0
            except Exception:  # noqa: BLE001
                logger.exception("解析 WM_HOTKEY 原生事件异常")
        return False, 0


class GlobalHotkeyManager(QObject):
    """管理 DeskMind 全局截图快捷键的注册、冲突检测、后台触发与退出释放。"""

    hotkey_triggered = Signal()
    status_changed = Signal(object)  # HotkeyCheckResult

    _NEXT_ATOM_ID = 0x5A10

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._hotkey_id = GlobalHotkeyManager._NEXT_ATOM_ID
        GlobalHotkeyManager._NEXT_ATOM_ID += 2
        self._probe_id = self._hotkey_id + 1

        self._user32 = (
            ctypes.WinDLL("user32", use_last_error=True)
            if sys.platform == "win32"
            else None
        )
        self._message_widget: QWidget | None = None
        self._hwnd: int = 0
        self._event_filter: _Win32HotkeyEventFilter | None = None
        self._registered = False
        self._active_shortcut: str = ""
        self._last_result = HotkeyCheckResult(
            ok=False,
            status=HotkeyStatus.DISABLED,
            shortcut=DEFAULT_CAPTURE_HOTKEY,
            message="快捷截图未启用",
        )
        self._ensure_native_receiver()

    def _ensure_native_receiver(self) -> None:
        if sys.platform != "win32" or self._event_filter is not None:
            return
        qt_app = QApplication.instance()
        if qt_app is None:
            return
        # 创建永不显示的原生 QWidget 作为固定 HWND，主窗口最小化到托盘时仍稳定接收 WM_HOTKEY
        self._message_widget = QWidget()
        self._message_widget.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        self._hwnd = int(self._message_widget.winId())
        self._event_filter = _Win32HotkeyEventFilter(
            target_hwnd=self._hwnd,
            hotkey_id=self._hotkey_id,
            callback=self._on_native_hotkey,
        )
        qt_app.installNativeEventFilter(self._event_filter)

    def _on_native_hotkey(self) -> None:
        if not self._registered:
            return
        logger.info("收到全局截图快捷键触发: {}", self._active_shortcut)
        self.hotkey_triggered.emit()

    @property
    def is_registered(self) -> bool:
        return self._registered

    @property
    def active_shortcut(self) -> str:
        return self._active_shortcut

    @property
    def last_result(self) -> HotkeyCheckResult:
        return self._last_result

    @property
    def native_hwnd(self) -> int:
        return self._hwnd

    @property
    def hotkey_id(self) -> int:
        return self._hotkey_id

    def test_hotkey(self, shortcut: str) -> HotkeyCheckResult:
        """检测指定快捷键是否合法及是否与系统或其他软件冲突（不改变当前生效状态）。"""
        parsed, err = parse_hotkey_string(shortcut)
        if parsed is None:
            return HotkeyCheckResult(
                ok=False,
                status=HotkeyStatus.INVALID,
                shortcut=(shortcut or "").strip(),
                message=err,
            )

        if sys.platform != "win32" or self._user32 is None:
            return HotkeyCheckResult(
                ok=False,
                status=HotkeyStatus.UNSUPPORTED,
                shortcut=parsed.display,
                message="当前操作系统不支持 Win32 RegisterHotKey",
            )

        self._ensure_native_receiver()
        # 若检测的正是当前已由本实例注册的快捷键，直接判定可用
        if self._registered and self._active_shortcut == parsed.display:
            return HotkeyCheckResult(
                ok=True,
                status=HotkeyStatus.ACTIVE,
                shortcut=parsed.display,
                message=f"快捷键 {parsed.display} 已生效且无冲突（后台运行时可随时触发）",
            )

        ok = bool(
            self._user32.RegisterHotKey(
                wintypes.HWND(self._hwnd),
                self._probe_id,
                parsed.modifiers | MOD_NOREPEAT,
                parsed.vk,
            )
        )
        if ok:
            self._user32.UnregisterHotKey(wintypes.HWND(self._hwnd), self._probe_id)
            return HotkeyCheckResult(
                ok=True,
                status=HotkeyStatus.ACTIVE,
                shortcut=parsed.display,
                message=f"快捷键 {parsed.display} 可用，未检测到冲突",
            )

        err_code = ctypes.get_last_error()
        if err_code == ERROR_HOTKEY_ALREADY_REGISTERED:
            return HotkeyCheckResult(
                ok=False,
                status=HotkeyStatus.CONFLICT,
                shortcut=parsed.display,
                message=f"快捷键 {parsed.display} 已被其他程序或系统占用（错误码 1409），请更换组合键",
                error_code=err_code,
            )
        return HotkeyCheckResult(
            ok=False,
            status=HotkeyStatus.ERROR,
            shortcut=parsed.display,
            message=f"快捷键 {parsed.display} 检测失败（Win32 错误码 {err_code}）",
            error_code=err_code,
        )

    def register(self, shortcut: str) -> HotkeyCheckResult:
        """注册并启用全局快捷键；若目标冲突则不会静默吞错。"""
        parsed, err = parse_hotkey_string(shortcut)
        if parsed is None:
            res = HotkeyCheckResult(
                ok=False,
                status=HotkeyStatus.INVALID,
                shortcut=(shortcut or "").strip(),
                message=err,
            )
            self._last_result = res
            self.status_changed.emit(res)
            return res

        if sys.platform != "win32" or self._user32 is None:
            res = HotkeyCheckResult(
                ok=False,
                status=HotkeyStatus.UNSUPPORTED,
                shortcut=parsed.display,
                message="当前操作系统不支持 Win32 RegisterHotKey",
            )
            self._last_result = res
            self.status_changed.emit(res)
            return res

        self._ensure_native_receiver()

        # 如果已经注册了相同快捷键，直接返回成功
        if self._registered and self._active_shortcut == parsed.display:
            res = HotkeyCheckResult(
                ok=True,
                status=HotkeyStatus.ACTIVE,
                shortcut=parsed.display,
                message=f"全局快捷键 {parsed.display} 已生效",
            )
            self._last_result = res
            self.status_changed.emit(res)
            return res

        # 若切换为新快捷键，先探测冲突，避免新快捷键冲突时丢失原有快捷键
        prev_shortcut = self._active_shortcut if self._registered else ""
        if self._registered:
            self._unregister_native_only()

        ok = bool(
            self._user32.RegisterHotKey(
                wintypes.HWND(self._hwnd),
                self._hotkey_id,
                parsed.modifiers | MOD_NOREPEAT,
                parsed.vk,
            )
        )
        if ok:
            self._registered = True
            self._active_shortcut = parsed.display
            res = HotkeyCheckResult(
                ok=True,
                status=HotkeyStatus.ACTIVE,
                shortcut=parsed.display,
                message=f"全局快捷键 {parsed.display} 已生效（后台可用）",
            )
            logger.info("全局快捷键注册成功: {}", parsed.display)
        else:
            err_code = ctypes.get_last_error()
            if err_code == ERROR_HOTKEY_ALREADY_REGISTERED:
                msg = f"快捷键 {parsed.display} 冲突：已被系统或其他应用占用（错误码 1409）"
                status = HotkeyStatus.CONFLICT
            else:
                msg = f"注册快捷键 {parsed.display} 失败（Win32 错误码 {err_code}）"
                status = HotkeyStatus.ERROR
            logger.warning("全局快捷键注册失败: shortcut={} code={}", parsed.display, err_code)

            # 尝试恢复之前成功的快捷键（若存在且与失败项不同）
            if prev_shortcut and prev_shortcut != parsed.display:
                prev_parsed, _ = parse_hotkey_string(prev_shortcut)
                if prev_parsed is not None and bool(
                    self._user32.RegisterHotKey(
                        wintypes.HWND(self._hwnd),
                        self._hotkey_id,
                        prev_parsed.modifiers | MOD_NOREPEAT,
                        prev_parsed.vk,
                    )
                ):
                    self._registered = True
                    self._active_shortcut = prev_parsed.display

            res = HotkeyCheckResult(
                ok=False,
                status=status,
                shortcut=parsed.display,
                message=msg,
                error_code=err_code,
            )

        self._last_result = res
        self.status_changed.emit(res)
        return res

    def _unregister_native_only(self) -> None:
        if self._registered and self._user32 is not None and sys.platform == "win32":
            try:
                self._user32.UnregisterHotKey(wintypes.HWND(self._hwnd), self._hotkey_id)
            except Exception:  # noqa: BLE001
                logger.exception("释放全局快捷键异常")
        self._registered = False
        self._active_shortcut = ""

    def unregister(self, reason: str = "快捷截图已关闭") -> HotkeyCheckResult:
        """注销当前已注册的全局快捷键。"""
        prev = self._active_shortcut or self._last_result.shortcut or DEFAULT_CAPTURE_HOTKEY
        was_reg = self._registered
        self._unregister_native_only()
        if was_reg:
            logger.info("已释放全局快捷键: {}", prev)
        res = HotkeyCheckResult(
            ok=True,
            status=HotkeyStatus.DISABLED,
            shortcut=prev,
            message=reason,
        )
        self._last_result = res
        self.status_changed.emit(res)
        return res

    def shutdown(self) -> None:
        """退出程序时彻底注销快捷键、移除事件过滤器并销毁隐藏消息窗口。"""
        self._unregister_native_only()
        qt_app = QApplication.instance()
        if self._event_filter is not None and qt_app is not None:
            try:
                qt_app.removeNativeEventFilter(self._event_filter)
            except Exception:  # noqa: BLE001
                pass
        self._event_filter = None
        if self._message_widget is not None:
            try:
                self._message_widget.close()
                self._message_widget.deleteLater()
            except Exception:  # noqa: BLE001
                pass
            self._message_widget = None
        self._hwnd = 0
