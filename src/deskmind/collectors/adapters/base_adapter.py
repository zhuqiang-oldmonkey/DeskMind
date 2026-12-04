"""聊天软件监控适配器统一抽象基类。

严格遵守隐私与稳定性边界：
- 仅操作白名单进程与用户指定的单个窗口句柄。
- 绝不读取内存、不注入 DLL、不扫描整个桌面、不将聊天正文写入普通日志。
"""

from abc import ABC
import re
from typing import Any

from loguru import logger

from deskmind.collectors.models import (
    AdapterReadResult,
    HealthCheckResult,
    ProcessInfo,
    UIACapabilityLevel,
    UIACapabilityReport,
    UITreeInspection,
    UITreeNode,
    VisibleMessage,
    WindowInfo,
)
from deskmind.collectors.uia_utils import (
    com_thread_scope,
    connect_uia_window,
    sample_uia_tree,
)
from deskmind.collectors.win32_utils import (
    find_processes_by_names,
    find_top_level_windows_for_pids,
    get_window_info,
    is_window_alive,
)
from deskmind.utils.datetime_utils import now_str

# 常见时间分割条格式（用于识别独立时间节点，避免误判为正文）
_TIME_PATTERN = re.compile(
    r"^(?:"
    r"\d{1,2}:\d{2}"
    r"|(?:昨天|前天|今天|星期[一二三四五六日天]|周[一二三四五六日天])\s*\d{1,2}:\d{2}"
    r"|\d{4}[/-]\d{1,2}[/-]\d{1,2}(?:\s+\d{1,2}:\d{2})?"
    r"|\d{1,2}月\d{1,2}日(?:\s+\d{1,2}:\d{2})?"
    r")$"
)

# 常见桌面客户端界面按钮/菜单噪音词（严禁误识别为聊天消息）
_COMMON_UI_NOISE: frozenset[str] = frozenset(
    {
        "最小化",
        "最大化",
        "还原",
        "关闭",
        "置顶",
        "取消置顶",
        "搜索",
        "发起群聊",
        "聊天",
        "通讯录",
        "收藏",
        "聊天文件",
        "朋友圈",
        "看一看",
        "搜一搜",
        "小程序面板",
        "手机",
        "设置及其他",
        "设置",
        "更多",
        "发送",
        "发送(S)",
        "表情",
        "发送文件",
        "截图",
        "聊天记录",
        "语音聊天",
        "视频聊天",
        "工作台",
        "日历",
        "文档",
        "云文档",
        "邮件",
        "会议",
        "协作",
        "消息",
        "联系",
        "联系人",
        "群聊",
        "好友",
        "动态",
        "新建",
        "返回",
        "刷新",
    }
)


class BaseChatAdapter(ABC):
    """四个桌面聊天软件适配器的统一接口与安全公共实现。"""

    app_key: str = "base"
    app_name: str = "未命名软件"
    primary_process_names: set[str] = set()
    auxiliary_process_names: set[str] = set()
    preferred_window_classes: set[str] = set()
    excluded_window_classes: set[str] = set()
    chat_list_keywords: tuple[str, ...] = ("会话", "联系人", "session", "contact", "chat_list")
    message_area_keywords: tuple[str, ...] = ("消息", "message", "chat_message", "msg_list")
    extra_ui_noise: frozenset[str] = frozenset()

    def __init__(self) -> None:
        self._connected_hwnd: int | None = None
        self._connected_window: WindowInfo | None = None

    @property
    def connected_hwnd(self) -> int | None:
        return self._connected_hwnd

    @property
    def connected_window(self) -> WindowInfo | None:
        return self._connected_window

    def detect_process(self) -> list[ProcessInfo]:
        """检测该聊天软件的主进程是否存在（仅查进程快照，不读内存）。"""
        return find_processes_by_names(self.primary_process_names)

    def detect_auxiliary_processes(self) -> list[ProcessInfo]:
        """检测辅助子进程（仅用于诊断展示，不作为主聊天窗匹配来源）。"""
        if not self.auxiliary_process_names:
            return []
        return find_processes_by_names(self.auxiliary_process_names)

    def find_windows(self, include_hidden: bool = False) -> list[WindowInfo]:
        """仅枚举属于该软件主进程 PID 的顶层窗口，并按客户端特征过滤与排序。"""
        processes = self.detect_process()
        if not processes:
            return []

        pid_map = {proc.pid: proc.name for proc in processes}
        windows = find_top_level_windows_for_pids(
            pids=set(pid_map.keys()),
            pid_to_name=pid_map,
            include_hidden=include_hidden,
            exclude_classes=self.excluded_window_classes,
        )
        filtered = [w for w in windows if self._is_candidate_window(w)]
        filtered.sort(
            key=lambda w: (
                0 if w.is_accessible else (1 if w.is_minimized else 2),
                0 if self._is_preferred_window(w) else 1,
                -(w.width * w.height),
            )
        )
        return filtered

    def _is_candidate_window(self, window: WindowInfo) -> bool:
        """子类可覆盖以过滤非聊天辅助浮窗。"""
        if window.class_name in self.excluded_window_classes:
            return False
        if not window.title.strip() and not self._is_preferred_window(window):
            return False
        return True

    def _is_preferred_window(self, window: WindowInfo) -> bool:
        return window.class_name in self.preferred_window_classes

    def connect(self, hwnd: int | None = None) -> WindowInfo:
        """连接到指定目标窗口并验证 UIA 顶层对象可访问。"""
        target_info: WindowInfo | None = None
        if hwnd is not None:
            processes = self.detect_process()
            pid_map = {p.pid: p.name for p in processes}
            info = get_window_info(hwnd)
            if info is None:
                raise RuntimeError(f"{self.app_name} 目标窗口 HWND={hwnd} 不存在或已关闭")
            if pid_map and info.pid not in pid_map:
                raise RuntimeError(
                    f"安全拦截：窗口 HWND={hwnd} (PID={info.pid}) 不属于 {self.app_name}"
                )
            info.process_name = pid_map.get(info.pid, info.process_name)
            target_info = info
        else:
            candidates = self.find_windows(include_hidden=True)
            accessible = [w for w in candidates if w.is_accessible]
            if accessible:
                target_info = accessible[0]
            elif candidates:
                target_info = candidates[0]
            else:
                raise RuntimeError(f"未找到可连接的 {self.app_name} 窗口")

        if target_info.is_minimized:
            raise RuntimeError(
                f"{self.app_name} 窗口「{target_info.title or target_info.hwnd}」当前已最小化，请先还原窗口"
            )
        if not target_info.is_visible:
            raise RuntimeError(
                f"{self.app_name} 窗口当前不可见（可能隐藏在系统托盘），请先打开主窗口"
            )

        with com_thread_scope():
            wrapper = connect_uia_window(target_info.hwnd)
            # 读取顶层元素属性验证 UIA 通信通畅（不修改窗口状态）
            _ = wrapper.element_info.control_type

        self._connected_hwnd = target_info.hwnd
        self._connected_window = target_info
        logger.info(
            f"[{self.app_key}] UIA 连接成功: HWND={target_info.hwnd}, class={target_info.class_name}"
        )
        return target_info

    def inspect_ui_tree(
        self, max_depth: int = 5, max_nodes: int = 200
    ) -> UITreeInspection:
        """对当前已连接的目标窗口执行受限 UIA 控件树采样。"""
        if self._connected_hwnd is None:
            return UITreeInspection(
                hwnd=0,
                success=False,
                error=f"{self.app_name} 尚未连接目标窗口",
            )
        if not is_window_alive(self._connected_hwnd):
            hwnd = self._connected_hwnd
            self.disconnect()
            return UITreeInspection(
                hwnd=hwnd,
                success=False,
                error="目标窗口已关闭或进程已退出",
            )

        try:
            with com_thread_scope():
                wrapper = connect_uia_window(self._connected_hwnd)
                inspection = sample_uia_tree(
                    wrapper=wrapper,
                    hwnd=self._connected_hwnd,
                    max_depth=max_depth,
                    max_nodes=max_nodes,
                )
            self._annotate_tree_regions(inspection)
            return inspection
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[{self.app_key}] UIA 树采样失败 (HWND={self._connected_hwnd}): {exc}")
            return UITreeInspection(
                hwnd=self._connected_hwnd,
                success=False,
                error=str(exc),
            )

    def read_visible_messages(
        self,
        limit: int = 30,
        max_depth: int = 6,
        max_nodes: int = 260,
    ) -> AdapterReadResult:
        """读取已连接目标窗口当前可见区域内的可访问消息（绝不写入普通日志）。"""
        checked_at = now_str()
        if self._connected_hwnd is None or self._connected_window is None:
            return AdapterReadResult(
                app_key=self.app_key,
                app_name=self.app_name,
                checked_at=checked_at,
                success=False,
                capability=UIACapabilityReport(
                    level=UIACapabilityLevel.INACCESSIBLE,
                    missing_fields=["UIA连接", "消息正文", "发送人", "消息时间"],
                    notes=["尚未连接目标窗口"],
                ),
                error=f"{self.app_name} 尚未连接目标窗口",
            )

        hwnd = self._connected_hwnd
        win_info = get_window_info(hwnd, self._connected_window.process_name)
        if win_info is None:
            self.disconnect()
            return AdapterReadResult(
                app_key=self.app_key,
                app_name=self.app_name,
                hwnd=hwnd,
                checked_at=checked_at,
                success=False,
                capability=UIACapabilityReport(
                    level=UIACapabilityLevel.INACCESSIBLE,
                    missing_fields=["UIA连接", "消息正文", "发送人", "消息时间"],
                    notes=["目标窗口已关闭"],
                ),
                error="目标窗口已关闭",
            )
        self._connected_window = win_info

        inspection = self.inspect_ui_tree(max_depth=max_depth, max_nodes=max_nodes)
        if not inspection.success:
            return AdapterReadResult(
                app_key=self.app_key,
                app_name=self.app_name,
                hwnd=hwnd,
                window_title=win_info.title,
                checked_at=checked_at,
                success=False,
                tree_summary=inspection,
                capability=UIACapabilityReport(
                    can_connect=True,
                    can_read_tree=False,
                    level=UIACapabilityLevel.NEEDS_OCR,
                    missing_fields=["控件树", "消息正文", "发送人", "消息时间"],
                    needs_ocr_fallback=True,
                    notes=[inspection.error or "无法读取 UIA 控件树"],
                ),
                error=inspection.error or "无法读取 UIA 控件树",
            )

        messages, capability = self._extract_messages_and_capability(
            win_info=win_info,
            inspection=inspection,
            limit=limit,
        )

        # 隐私保护：普通日志仅记录统计计数与能力等级，绝不输出任何消息内容
        logger.info(
            f"[{self.app_key}] 读取测试完成: HWND={hwnd}, nodes={inspection.node_count}, "
            f"messages={len(messages)}, level={capability.level.value}"
        )
        return AdapterReadResult(
            app_key=self.app_key,
            app_name=self.app_name,
            hwnd=hwnd,
            window_title=win_info.title,
            checked_at=checked_at,
            success=True,
            messages=messages,
            tree_summary=inspection,
            capability=capability,
        )

    def health_check(self) -> HealthCheckResult:
        """检查目标进程与已连接窗口句柄的存活健康状态（不读取聊天正文）。"""
        checked_at = now_str()
        processes = self.detect_process()
        running = len(processes) > 0

        if not running:
            if self._connected_hwnd is not None:
                self.disconnect()
            return HealthCheckResult(
                app_key=self.app_key,
                checked_at=checked_at,
                process_running=False,
                window_alive=False,
                connected=False,
                healthy=False,
                message=f"{self.app_name} 进程未运行",
            )

        if self._connected_hwnd is None:
            return HealthCheckResult(
                app_key=self.app_key,
                checked_at=checked_at,
                process_running=True,
                window_alive=False,
                connected=False,
                healthy=True,
                message=f"{self.app_name} 进程运行中（未连接目标窗口）",
            )

        alive = is_window_alive(self._connected_hwnd)
        if not alive:
            self.disconnect()
            return HealthCheckResult(
                app_key=self.app_key,
                checked_at=checked_at,
                process_running=True,
                window_alive=False,
                connected=False,
                healthy=False,
                message="目标窗口已关闭，已自动断开连接",
            )

        info = get_window_info(self._connected_hwnd)
        if info is not None and info.is_minimized:
            return HealthCheckResult(
                app_key=self.app_key,
                checked_at=checked_at,
                process_running=True,
                window_alive=True,
                connected=True,
                healthy=True,
                message="目标窗口已最小化（等待还原）",
            )

        return HealthCheckResult(
            app_key=self.app_key,
            checked_at=checked_at,
            process_running=True,
            window_alive=True,
            connected=True,
            healthy=True,
            message=f"已连接 HWND={self._connected_hwnd}",
        )

    def disconnect(self) -> None:
        """主动断开与目标窗口的连接状态。"""
        if self._connected_hwnd is not None:
            logger.info(f"[{self.app_key}] 断开目标窗口 HWND={self._connected_hwnd}")
        self._connected_hwnd = None
        self._connected_window = None

    # ------------------------------------------------------------------
    # 控件树结构识别与保守消息抽取（严禁把标题/联系人误当聊天消息）
    # ------------------------------------------------------------------

    def _annotate_tree_regions(self, inspection: UITreeInspection) -> None:
        for node in inspection.sample_nodes:
            marker = f"{node.name} {node.automation_id} {node.class_name}".lower()
            if node.control_type in ("List", "Tree", "Pane", "Group", "Tab"):
                if any(kw.lower() in marker for kw in self.chat_list_keywords):
                    inspection.has_chat_list = True
                if any(kw.lower() in marker for kw in self.message_area_keywords):
                    inspection.has_message_area = True

    def _is_noise_text(self, text: str, window_title: str) -> bool:
        cleaned = text.strip()
        if not cleaned or len(cleaned) < 2:
            return True
        if window_title and cleaned == window_title.strip():
            return True
        if cleaned in _COMMON_UI_NOISE or cleaned in self.extra_ui_noise:
            return True
        # 过滤纯数字角标（如未读消息数 1、99+）
        if re.fullmatch(r"\d+\+?", cleaned):
            return True
        return False

    def _rect_inside(
        self, child: tuple[int, int, int, int], parent: tuple[int, int, int, int]
    ) -> bool:
        if parent == (0, 0, 0, 0) or child == (0, 0, 0, 0):
            return False
        return (
            child[0] >= parent[0] - 8
            and child[1] >= parent[1] - 8
            and child[2] <= parent[2] + 8
            and child[3] <= parent[3] + 8
        )

    def _extract_messages_and_capability(
        self,
        win_info: WindowInfo,
        inspection: UITreeInspection,
        limit: int,
    ) -> tuple[list[VisibleMessage], UIACapabilityReport]:
        """从 UIA 采样树中保守解析消息区域文本，并诚实评估字段支持度。"""
        nodes = inspection.sample_nodes
        chat_list_rects: list[tuple[int, int, int, int]] = []
        message_area_rects: list[tuple[int, int, int, int]] = []

        for node in nodes:
            if node.depth == 0:
                continue
            marker = f"{node.name} {node.automation_id} {node.class_name}".lower()
            if node.control_type in ("List", "Tree", "Pane", "Group", "Document"):
                if any(kw.lower() in marker for kw in self.chat_list_keywords):
                    if node.rect != (0, 0, 0, 0):
                        chat_list_rects.append(node.rect)
                elif any(kw.lower() in marker for kw in self.message_area_keywords):
                    if node.rect != (0, 0, 0, 0):
                        message_area_rects.append(node.rect)

        # 仅提取位于明确消息区域内的节点，绝不把左侧会话/联系人列表误当成消息
        candidate_nodes: list[UITreeNode] = []
        has_explicit_msg_area = len(message_area_rects) > 0

        if has_explicit_msg_area:
            for node in nodes:
                if node.depth <= 1:
                    continue
                if node.control_type not in ("ListItem", "Text", "Document", "Group"):
                    continue
                if any(self._rect_inside(node.rect, cl_rect) for cl_rect in chat_list_rects):
                    continue
                if any(self._rect_inside(node.rect, m_rect) for m_rect in message_area_rects):
                    # 跳过消息容器自身
                    if node.rect in message_area_rects and node.control_type in ("List", "Pane", "Group"):
                        continue
                    candidate_nodes.append(node)

        messages: list[VisibleMessage] = []
        seen_contents: set[str] = set()
        current_timestamp: str | None = None
        any_sender = False
        any_timestamp = False

        for node in candidate_nodes:
            text = node.name.strip()
            if not text:
                continue
            if _TIME_PATTERN.match(text):
                current_timestamp = text
                any_timestamp = True
                continue
            if self._is_noise_text(text, win_info.title):
                continue

            sender: str | None = None
            content = text
            ts = current_timestamp

            # 识别结构化 "发送人 [时间]: 正文" 或 "发送人: 正文"（需为 ListItem 或明确消息项）
            structured = re.match(
                r"^([^\s:：]{1,24})\s+(?:(\d{1,2}:\d{2})\s+)?[:：]\s*(.+)$",
                text,
            )
            if structured:
                sender = structured.group(1).strip()
                if structured.group(2):
                    ts = structured.group(2).strip()
                    any_timestamp = True
                content = structured.group(3).strip()
                any_sender = True
            else:
                inline_sender = re.match(r"^([^\s:：]{1,20})[:：]\s+(.+)$", text)
                if inline_sender and node.control_type == "ListItem":
                    sender = inline_sender.group(1).strip()
                    content = inline_sender.group(2).strip()
                    any_sender = True

            if self._is_noise_text(content, win_info.title):
                continue
            dedup_key = f"{sender or ''}|{ts or ''}|{content}"
            if dedup_key in seen_contents:
                continue
            seen_contents.add(dedup_key)

            messages.append(
                VisibleMessage(
                    content=content,
                    sender=sender,
                    timestamp=ts,
                    source_control_type=node.control_type,
                    confidence_note="来自 UIA 消息区节点",
                )
            )
            if len(messages) >= limit:
                break

        can_read_tree = inspection.node_count > 1
        can_read_messages = len(messages) > 0
        can_distinguish_bubble = has_explicit_msg_area and can_read_messages

        missing: list[str] = []
        notes: list[str] = list(self._client_specific_notes(win_info, inspection, has_explicit_msg_area))

        if not can_read_tree:
            missing.extend(["控件树子节点", "聊天列表", "消息正文", "发送人", "消息时间"])
            notes.append("UIA 仅返回顶层窗口节点，未暴露内部子控件树（常见于未开启无障碍渲染的 Qt/Chromium 窗口）。")
        else:
            if not inspection.has_chat_list:
                missing.append("聊天列表")
            if not has_explicit_msg_area:
                missing.append("当前聊天消息区")
                notes.append("未在 UIA 树中识别到明确的消息列表容器；为避免误判窗口标题或联系人名称，未提取非消息区文本。")
            if not can_read_messages:
                missing.append("消息正文")
            if not any_sender:
                missing.append("发送人")
            if not any_timestamp:
                missing.append("消息时间")

        if can_read_messages and any_sender and any_timestamp:
            level = UIACapabilityLevel.FULL
            needs_ocr = False
        elif can_read_messages:
            level = UIACapabilityLevel.PARTIAL
            needs_ocr = False
            notes.append("可读取消息正文，但部分元字段（发送人或时间）未在 UIA 文本节点中完整暴露。")
        else:
            level = UIACapabilityLevel.NEEDS_OCR
            needs_ocr = True

        capability = UIACapabilityReport(
            can_connect=True,
            can_read_tree=can_read_tree,
            can_identify_chat_list=inspection.has_chat_list,
            can_identify_active_chat=has_explicit_msg_area,
            can_read_message_text=can_read_messages,
            can_identify_sender=any_sender,
            can_identify_timestamp=any_timestamp,
            can_distinguish_bubble=can_distinguish_bubble,
            level=level,
            missing_fields=missing,
            needs_ocr_fallback=needs_ocr,
            notes=notes,
        )
        return (messages, capability)

    def _client_specific_notes(
        self,
        win_info: WindowInfo,
        inspection: UITreeInspection,
        has_msg_area: bool,
    ) -> list[str]:
        """子类可补充客户端架构专属诊断说明。"""
        _ = (win_info, inspection, has_msg_area)
        return []
