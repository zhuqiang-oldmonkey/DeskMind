"""微信 PC 4.x PrintWindow 单窗口捕获与 OCR POC 独立验证脚本。

用途：
- 在 Windows Default 桌面对真实微信 PC 4.x (`Weixin.exe`) 测试：
  正常显示、被遮挡、最小化、托盘隐藏 四种状态下的单窗口捕获表现；
- 检查是否出现黑屏帧、空白帧或内容缺失；
- 全程在内存中完成，绝不保存聊天截图文件、绝不截全屏。

用法：
    .venv\\Scripts\\python.exe scripts\\test_wechat_capture.py
    .venv\\Scripts\\python.exe scripts\\test_wechat_capture.py --hwnd 263756 --ocr --show-preview
"""

import argparse
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from deskmind.collectors.adapters.wechat import WeChatAdapter  # noqa: E402
from deskmind.collectors.models import WeChatRoiConfig  # noqa: E402
from deskmind.collectors.win32_utils import get_desktop_context  # noqa: E402
from deskmind.collectors.window_capture import (  # noqa: E402
    capture_window_printwindow,
    compute_wechat_roi_rects,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="微信 PC 4.x PrintWindow 单窗口捕获与 OCR 内存验证 POC"
    )
    parser.add_argument("--hwnd", type=int, default=None, help="指定微信目标窗口 HWND")
    parser.add_argument(
        "--layout",
        choices=["auto", "main", "standalone"],
        default="auto",
        help="微信窗口布局模式",
    )
    parser.add_argument("--ocr", action="store_true", help="捕获成功后运行本地 RapidOCR 识别测试")
    parser.add_argument(
        "--show-preview",
        action="store_true",
        help="在本地终端显示截断的消息预览（默认脱敏）",
    )
    args = parser.parse_args(argv)

    ctx = get_desktop_context()
    print("=" * 72)
    print("DeskMind 2.2 — 微信 PC 4.x PrintWindow 单窗口捕获 POC")
    print("=" * 72)
    print(
        f"当前桌面: {ctx.window_station}\\{ctx.desktop_name} (Default={ctx.is_default_desktop})"
    )
    if ctx.note:
        print(f"[环境提示] {ctx.note}")

    adapter = WeChatAdapter()
    procs = adapter.detect_process()
    print(f"微信主进程数: {len(procs)}")
    windows = adapter.find_windows(include_hidden=True)

    if not windows and args.hwnd is None:
        print("未枚举到微信顶层窗口（请确认微信在 Default 桌面打开且未退出）。")
        return 0

    for w in windows[:6]:
        print(
            f"  窗口候选: HWND={w.hwnd} | Class={w.class_name} | Title={w.title!r} "
            f"| Visible={w.is_visible} | Minimized={w.is_minimized} | Size={w.width}x{w.height}"
        )

    target_hwnd = args.hwnd if args.hwnd is not None else windows[0].hwnd
    target_title = next((w.title for w in windows if w.hwnd == target_hwnd), "微信")
    print("-" * 72)
    print(f"开始测试目标窗口: HWND={target_hwnd} ({target_title!r})")

    cap = capture_window_printwindow(target_hwnd, check_occlusion=True)
    print(f"捕获方式: {cap.method}")
    print(f"捕获状态: {cap.status.value} ({cap.status.label})")
    print(
        f"尺寸: {cap.width}x{cap.height} | 可见={cap.is_visible} | 最小化={cap.is_minimized} "
        f"| 被遮挡={cap.is_occluded} | 耗时={cap.elapsed_ms:.1f}ms"
    )
    print(
        f"画面统计: 平均亮度={cap.mean_brightness:.1f}, 标准差={cap.std_brightness:.1f}（图片仅在内存，未落盘）"
    )
    print(f"说明: {cap.message}")

    if cap.ok and args.ocr:
        roi_cfg = WeChatRoiConfig(layout_mode=args.layout)
        rects = compute_wechat_roi_rects(cap.width, cap.height, target_title, roi_cfg)
        print(
            f"ROI 布局={rects['resolved_mode']} | 标题区={rects['header_rect']} | 消息区={rects['message_rect']}"
        )
        adapter.set_roi_config(roi_cfg)
        adapter.connect(hwnd=target_hwnd)
        try:
            res = adapter.read_visible_messages(limit=25)
            print(
                f"OCR 结果: channel={res.capture_channel}, conversation={res.conversation_title!r}, "
                f"messages={len(res.messages)}, elapsed={res.elapsed_ms:.1f}ms"
            )
            for idx, msg in enumerate(res.messages, start=1):
                preview = (
                    msg.content
                    if args.show_preview
                    else f"<已脱敏，长度 {len(msg.content)} 字符>"
                )
                print(
                    f"  {idx}. [{msg.direction.label}] [{msg.timestamp or '--:--'}] "
                    f"{msg.sender or '未知发送人'}: {preview}"
                )
        finally:
            adapter.disconnect()
    print("=" * 72)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
