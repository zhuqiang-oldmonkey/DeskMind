"""DeskMind 第二阶段（2.1）独立诊断脚本：检测四大聊天软件进程、目标窗口与 UIA 读取能力。

用法示例：
    .venv\\Scripts\\python.exe scripts\\inspect_windows.py
    .venv\\Scripts\\python.exe scripts\\inspect_windows.py --app wechat --uia
    .venv\\Scripts\\python.exe scripts\\inspect_windows.py --app dingtalk --hwnd 123456 --uia
    .venv\\Scripts\\python.exe scripts\\inspect_windows.py --uia --check-ocr

严格隐私与边界声明：
- 仅检测微信 PC、QQ、钉钉、飞书四个目标软件或用户显式指定的 --hwnd 窗口。
- 禁止扫描无关窗口的聊天内容，不读取进程内存，不将完整聊天内容写入普通日志。
"""

import argparse
import json
from pathlib import Path
import sys
from typing import Any

# 确保无需外部 PYTHONPATH 也可直接运行
PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from deskmind.collectors.adapters import (  # noqa: E402
    BaseChatAdapter,
    DingTalkAdapter,
    FeishuAdapter,
    QQAdapter,
    WeChatAdapter,
)
from deskmind.collectors.ocr_probe import probe_capture_and_ocr_feasibility  # noqa: E402
from deskmind.collectors.win32_utils import get_desktop_context, get_window_info  # noqa: E402


def _build_adapters() -> dict[str, BaseChatAdapter]:
    return {
        "wechat": WeChatAdapter(),
        "qq": QQAdapter(),
        "dingtalk": DingTalkAdapter(),
        "feishu": FeishuAdapter(),
    }


def _mask_text(text: str, show_preview: bool) -> str:
    if show_preview:
        return text if len(text) <= 48 else f"{text[:45]}..."
    return f"<已脱敏，长度 {len(text)} 字符；如需本地预览请附加 --show-preview>"


def _diagnose_adapter(
    adapter: BaseChatAdapter,
    target_hwnd: int | None,
    title_filter: str,
    run_uia: bool,
    max_depth: int,
    max_nodes: int,
    show_preview: bool,
) -> dict[str, Any]:
    processes = adapter.detect_process()
    aux_processes = adapter.detect_auxiliary_processes()
    windows = adapter.find_windows(include_hidden=True)

    if title_filter:
        windows = [
            w for w in windows if title_filter.lower() in (w.title or "").lower()
        ]

    report: dict[str, Any] = {
        "app_key": adapter.app_key,
        "app_name": adapter.app_name,
        "running": len(processes) > 0,
        "primary_process_names": sorted(adapter.primary_process_names),
        "processes": [p.model_dump() for p in processes],
        "auxiliary_process_count": len(aux_processes),
        "windows": [w.model_dump() for w in windows],
        "uia_test": None,
    }

    if not run_uia:
        return report

    chosen_hwnd: int | None = target_hwnd
    if chosen_hwnd is None:
        accessible = [w for w in windows if w.is_accessible]
        if accessible:
            chosen_hwnd = accessible[0].hwnd
        elif windows:
            chosen_hwnd = windows[0].hwnd

    if chosen_hwnd is None:
        report["uia_test"] = {
            "executed": False,
            "reason": (
                "未发现可连接的顶层窗口（软件可能未运行、隐藏在托盘，或当前处于隔离桌面）"
            ),
        }
        return report

    try:
        adapter.connect(hwnd=chosen_hwnd)
        read_result = adapter.read_visible_messages(
            limit=20, max_depth=max_depth, max_nodes=max_nodes
        )
        report["uia_test"] = {
            "executed": True,
            "hwnd": chosen_hwnd,
            "window_title": read_result.window_title,
            "conversation_title": read_result.conversation_title,
            "capture_channel": read_result.capture_channel,
            "capture_status": read_result.capture_status,
            "elapsed_ms": read_result.elapsed_ms,
            "success": read_result.success,
            "error": read_result.error,
            "tree_node_count": (
                read_result.tree_summary.node_count if read_result.tree_summary else 0
            ),
            "control_type_counts": (
                read_result.tree_summary.control_type_counts
                if read_result.tree_summary
                else {}
            ),
            "capability": read_result.capability.model_dump(),
            "message_count": len(read_result.messages),
            "messages_preview": [
                {
                    "direction": m.direction.value,
                    "sender": m.sender,
                    "timestamp": m.timestamp,
                    "content": _mask_text(m.content, show_preview),
                }
                for m in read_result.messages[:5]
            ],
        }
    except Exception as exc:  # noqa: BLE001
        report["uia_test"] = {
            "executed": True,
            "hwnd": chosen_hwnd,
            "success": False,
            "error": str(exc),
        }
    finally:
        adapter.disconnect()

    return report


def _print_human_report(payload: dict[str, Any]) -> None:
    ctx = payload["desktop_context"]
    print("=" * 72)
    print("DeskMind 第二阶段（2.1）Windows 聊天软件窗口与 UIA 诊断报告")
    print("=" * 72)
    print(
        f"当前会话: Session {ctx['session_id']} | WindowStation: {ctx['window_station']} "
        f"| Desktop: {ctx['desktop_name']} (Default={ctx['is_default_desktop']})"
    )
    if ctx["note"]:
        print(f"[环境提示] {ctx['note']}")

    for app in payload["apps"]:
        print("-" * 72)
        status = f"运行中（主进程 {len(app['processes'])} 个" if app["running"] else "未运行"
        if app["running"]:
            if app["auxiliary_process_count"]:
                status += f"，辅助进程 {app['auxiliary_process_count']} 个"
            status += "）"
        print(f"[{app['app_name']}] 状态: {status}")

        if app["processes"]:
            pid_preview = ", ".join(
                f"{p['name']}(PID={p['pid']})" for p in app["processes"][:6]
            )
            if len(app["processes"]) > 6:
                pid_preview += f" ... 共 {len(app['processes'])} 个"
            print(f"  匹配进程: {pid_preview}")

        windows = app["windows"]
        if not windows:
            print("  顶层窗口: 未枚举到可见或带标题的顶层窗口")
        else:
            print(f"  顶层窗口 ({len(windows)} 个):")
            for w in windows[:6]:
                print(
                    f"    - HWND={w['hwnd']} | PID={w['pid']} | Class={w['class_name']} "
                    f"| Title={w['title']!r} | 可访问={w['is_accessible']} ({w['access_note']})"
                )

        uia = app.get("uia_test")
        if uia is not None:
            if not uia.get("executed"):
                print(f"  UIA 测试: 未执行 — {uia.get('reason')}")
            elif not uia.get("success"):
                print(f"  UIA 测试: 失败 (HWND={uia.get('hwnd')}) — {uia.get('error')}")
            else:
                cap = uia["capability"]
                print(
                    f"  UIA/OCR 测试: 已连接 HWND={uia['hwnd']} | 通道={uia.get('capture_channel', 'uia')} "
                    f"| 会话={uia.get('conversation_title') or '-'} | 采样节点={uia['tree_node_count']} "
                    f"| 能力等级={cap['level']}"
                )
                print(
                    "    字段能力: "
                    f"连接={cap['can_connect']}, 控件树={cap['can_read_tree']}, "
                    f"聊天列表={cap['can_identify_chat_list']}, 聊天区={cap['can_identify_active_chat']}, "
                    f"消息文字={cap['can_read_message_text']}, 发送人={cap['can_identify_sender']}, "
                    f"时间={cap['can_identify_timestamp']}, 气泡区分={cap['can_distinguish_bubble']}"
                )
                if cap["missing_fields"]:
                    print(f"    缺失字段: {', '.join(cap['missing_fields'])}")
                for note in cap["notes"]:
                    print(f"    说明: {note}")
                print(f"    可见消息条数: {uia['message_count']}")
                for msg in uia["messages_preview"]:
                    print(
                        f"      * [{msg['timestamp'] or '-'}] {msg['sender'] or '未知发送人'}: {msg['content']}"
                    )

    if payload.get("single_window"):
        sw = payload["single_window"]
        print("-" * 72)
        print(f"[指定窗口检测] HWND={sw['hwnd']} -> {sw['info']}")

    if payload.get("ocr_feasibility"):
        ocr = payload["ocr_feasibility"]
        print("-" * 72)
        print("[截图与 OCR 备用方案可行性探测（只读）]")
        print(
            f"  Windows Build: {ocr['windows_build']} | WGC 系统支持: {ocr['wgc_os_supported']} "
            f"| RapidOCR 已安装: {ocr['rapidocr_installed']} | ONNXRuntime 已安装: {ocr['onnxruntime_installed']}"
        )
        for note in ocr["notes"]:
            print(f"  - {note}")
    print("=" * 72)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="DeskMind 聊天软件进程、目标窗口与 UIA 可访问性诊断脚本"
    )
    parser.add_argument(
        "--app",
        choices=["all", "wechat", "qq", "dingtalk", "feishu"],
        default="all",
        help="指定要检测的软件（默认检测全部 4 个目标软件）",
    )
    parser.add_argument(
        "--hwnd",
        type=int,
        default=None,
        help="用户显式指定的单个目标窗口句柄（十进制整数）",
    )
    parser.add_argument(
        "--title",
        type=str,
        default="",
        help="按窗口标题关键字过滤目标软件的顶层窗口",
    )
    parser.add_argument(
        "--uia",
        action="store_true",
        help="对目标窗口执行 UIA 控件树与消息可访问性测试",
    )
    parser.add_argument("--max-depth", type=int, default=5)
    parser.add_argument("--max-nodes", type=int, default=180)
    parser.add_argument(
        "--show-preview",
        action="store_true",
        help="在本地控制台显示截断后的可见消息预览（默认脱敏）",
    )
    parser.add_argument(
        "--check-ocr",
        action="store_true",
        help="附带检查 Windows Graphics Capture 与 RapidOCR 技术可行性（只读）",
    )
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出诊断结果")
    args = parser.parse_args(argv)

    adapters = _build_adapters()
    selected_keys = list(adapters.keys()) if args.app == "all" else [args.app]

    desktop_ctx = get_desktop_context()
    apps_report: list[dict[str, Any]] = []
    single_window_report: dict[str, Any] | None = None

    if args.hwnd is not None and args.app == "all":
        info = get_window_info(args.hwnd)
        single_window_report = {
            "hwnd": args.hwnd,
            "info": info.model_dump() if info else None,
        }
    else:
        for key in selected_keys:
            adapter = adapters[key]
            apps_report.append(
                _diagnose_adapter(
                    adapter=adapter,
                    target_hwnd=args.hwnd if args.app != "all" else None,
                    title_filter=args.title,
                    run_uia=args.uia,
                    max_depth=args.max_depth,
                    max_nodes=args.max_nodes,
                    show_preview=args.show_preview,
                )
            )

    ocr_data = None
    if args.check_ocr:
        probe = probe_capture_and_ocr_feasibility()
        ocr_data = {
            "windows_version": probe.windows_version,
            "windows_build": probe.windows_build,
            "wgc_os_supported": probe.wgc_os_supported,
            "rapidocr_installed": probe.rapidocr_installed,
            "onnxruntime_installed": probe.onnxruntime_installed,
            "notes": probe.notes,
        }

    payload = {
        "desktop_context": desktop_ctx.model_dump(),
        "apps": apps_report,
        "single_window": single_window_report,
        "ocr_feasibility": ocr_data,
    }

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        _print_human_report(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
