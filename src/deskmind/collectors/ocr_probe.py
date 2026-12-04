"""Windows Graphics Capture 与 RapidOCR 技术可行性只读探测模块。

说明：本阶段仅做技术可行性核查，不执行持续窗口截图，不扫描整个桌面，不接入自动消息处理。
"""

from dataclasses import dataclass
import importlib.util
import platform
import sys


@dataclass(frozen=True)
class CaptureOcrFeasibility:
    """窗口截图与本地 OCR 备用方案的本机环境可行性结论。"""

    windows_version: str
    windows_build: int
    wgc_os_supported: bool
    rapidocr_installed: bool
    onnxruntime_installed: bool
    notes: list[str]


def probe_capture_and_ocr_feasibility() -> CaptureOcrFeasibility:
    """只读检查 WGC 操作系统支持度与 RapidOCR 本地安装状态。"""
    win_ver = platform.version()
    build = 0
    if sys.platform == "win32":
        try:
            build = int(sys.getwindowsversion().build)
        except Exception:  # noqa: BLE001
            build = 0

    # Windows Graphics Capture (WGC) 要求 Windows 10 1903 (Build 18362) 及以上
    wgc_supported = build >= 18362
    rapidocr_installed = (
        importlib.util.find_spec("rapidocr_onnxruntime") is not None
        or importlib.util.find_spec("rapidocr") is not None
    )
    onnx_installed = importlib.util.find_spec("onnxruntime") is not None

    notes: list[str] = []
    if wgc_supported:
        notes.append(
            f"当前系统 Windows Build {build} 支持 Windows Graphics Capture (WGC) 指定窗口 HWND 捕获（技术预留，本阶段未启用截图）。"
        )
    else:
        notes.append(
            f"当前系统 Build {build} 低于 18362，WGC 单窗口捕获不可用，后续需退回 PrintWindow / GDI 单窗口方案。"
        )

    if rapidocr_installed:
        notes.append("本地已检测到 RapidOCR，可在后续 2.2 阶段按需对 UIA 受限窗口启用局部 OCR。")
    else:
        notes.append(
            "当前运行环境未预装 rapidocr-onnxruntime（本阶段仅预留与验证可行性，不接入自动消息处理）。"
        )

    return CaptureOcrFeasibility(
        windows_version=win_ver,
        windows_build=build,
        wgc_os_supported=wgc_supported,
        rapidocr_installed=rapidocr_installed,
        onnxruntime_installed=onnx_installed,
        notes=notes,
    )
