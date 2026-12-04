"""DeskMind 设计令牌系统（参考 Linear 浅色中性色阶 + Todoist/TickTick 语义色）。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ThemeTokens:
    """统一的颜色、边框与语义令牌定义。"""

    name: str

    # 表面层级
    bg_canvas: str
    bg_sidebar: str
    bg_surface: str
    bg_surface_subtle: str
    bg_surface_hover: str
    bg_nav_active: str

    # 边框与分割线
    border_hairline: str
    border_strong: str

    # 文字层级
    text_primary: str
    text_secondary: str
    text_muted: str
    text_inverse: str

    # 品牌与交互强调色（克制的蓝紫色）
    accent: str
    accent_hover: str
    accent_soft: str
    accent_text: str

    # 语义色
    success: str
    success_soft: str
    warning: str
    warning_soft: str
    danger: str
    danger_soft: str
    info: str
    info_soft: str

    # 4 级优先级颜色（参考 Todoist 旗标体系）
    priority_urgent: str
    priority_high: str
    priority_normal: str
    priority_low: str

    # 滚动条
    scrollbar_thumb: str
    scrollbar_hover: str


# 默认现代浅色主题
LIGHT_TOKENS = ThemeTokens(
    name="light",
    bg_canvas="#F7F8F9",
    bg_sidebar="#FFFFFF",
    bg_surface="#FFFFFF",
    bg_surface_subtle="#F2F4F7",
    bg_surface_hover="#F4F5F8",
    bg_nav_active="#EEF0FE",
    border_hairline="#E5E7EB",
    border_strong="#D1D5DB",
    text_primary="#18181B",
    text_secondary="#52525B",
    text_muted="#8E929B",
    text_inverse="#FFFFFF",
    accent="#5E6AD2",
    accent_hover="#4E5AC0",
    accent_soft="#EEF0FE",
    accent_text="#4338CA",
    success="#16A34A",
    success_soft="#ECFDF3",
    warning="#D97706",
    warning_soft="#FEF3C7",
    danger="#DC2626",
    danger_soft="#FEF2F2",
    info="#2563EB",
    info_soft="#EFF6FF",
    priority_urgent="#DC2626",
    priority_high="#EA580C",
    priority_normal="#5E6AD2",
    priority_low="#9CA3AF",
    scrollbar_thumb="#D1D5DB",
    scrollbar_hover="#9CA3AF",
)

# 预留深色主题令牌（供后续主题切换扩展）
DARK_TOKENS = ThemeTokens(
    name="dark",
    bg_canvas="#111317",
    bg_sidebar="#16181D",
    bg_surface="#1B1E24",
    bg_surface_subtle="#232730",
    bg_surface_hover="#262A34",
    bg_nav_active="#262B47",
    border_hairline="#272A34",
    border_strong="#363B48",
    text_primary="#F4F4F5",
    text_secondary="#A1A1AA",
    text_muted="#71717A",
    text_inverse="#FFFFFF",
    accent="#6D78E6",
    accent_hover="#7D87EC",
    accent_soft="#262B47",
    accent_text="#A5B4FC",
    success="#22C55E",
    success_soft="#14532D",
    warning="#F59E0B",
    warning_soft="#451A03",
    danger="#EF4444",
    danger_soft="#450A0A",
    info="#3B82F6",
    info_soft="#172554",
    priority_urgent="#EF4444",
    priority_high="#F97316",
    priority_normal="#6D78E6",
    priority_low="#71717A",
    scrollbar_thumb="#363B48",
    scrollbar_hover="#52525B",
)

# 统一字体与尺寸规范
FONT_FAMILY_PRIMARY = '"Microsoft YaHei UI", "Segoe UI", sans-serif'
RADIUS_SM = 5
RADIUS_MD = 8
RADIUS_LG = 10
SIDEBAR_WIDTH = 220
TOPBAR_HEIGHT = 54
ROW_HEIGHT = 44
