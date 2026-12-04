"""全局 QSS 样式生成器，基于 ThemeTokens 保持全应用视觉一致性。"""

from deskmind.ui.tokens import (
    DARK_TOKENS,
    FONT_FAMILY_PRIMARY,
    LIGHT_TOKENS,
    ThemeTokens,
)


def build_stylesheet(t: ThemeTokens) -> str:
    """根据主题令牌生成克制、细腻的桌面效率软件 QSS。"""
    return f"""
QMainWindow, QDialog {{
    background-color: {t.bg_canvas};
    color: {t.text_primary};
}}

QWidget {{
    color: {t.text_primary};
    font-family: {FONT_FAMILY_PRIMARY};
    font-size: 13px;
}}

/* 左侧导航栏 */
QFrame#Sidebar {{
    background-color: {t.bg_sidebar};
    border-right: 1px solid {t.border_hairline};
}}

QLabel#BrandTitle {{
    color: {t.text_primary};
    font-size: 15px;
    font-weight: 700;
}}

QLabel#BrandSubtitle {{
    color: {t.text_muted};
    font-size: 11px;
}}

QLabel#NavSectionLabel {{
    color: {t.text_muted};
    font-size: 11px;
    font-weight: 600;
    padding: 4px 8px;
}}

QPushButton#NavButton {{
    background-color: transparent;
    color: {t.text_secondary};
    border: none;
    border-radius: 7px;
    padding: 7px 10px;
    text-align: left;
    font-size: 13px;
    font-weight: 500;
}}

QPushButton#NavButton:hover {{
    background-color: {t.bg_surface_hover};
    color: {t.text_primary};
}}

QPushButton#NavButton:checked {{
    background-color: {t.bg_nav_active};
    color: {t.accent_text};
    font-weight: 600;
}}

/* 顶部工作区栏 */
QFrame#TopBar {{
    background-color: {t.bg_surface};
    border-bottom: 1px solid {t.border_hairline};
}}

QLabel#TopBarTitle {{
    color: {t.text_primary};
    font-size: 15px;
    font-weight: 600;
}}

QLabel#TopBarSubtitle {{
    color: {t.text_muted};
    font-size: 12px;
}}

/* 内容容器 */
QFrame#SurfaceCard, QFrame#Panel {{
    background-color: {t.bg_surface};
    border: 1px solid {t.border_hairline};
    border-radius: 10px;
}}

QFrame#SubtleCard {{
    background-color: {t.bg_surface_subtle};
    border: 1px solid {t.border_hairline};
    border-radius: 8px;
}}

QFrame#BannerInfo {{
    background-color: {t.accent_soft};
    border: 1px solid {t.border_hairline};
    border-radius: 8px;
}}

QFrame#DetailInspector {{
    background-color: {t.bg_surface};
    border-left: 1px solid {t.border_hairline};
}}

QSplitter::handle {{
    background-color: {t.border_hairline};
}}

QLabel#PageTitle {{
    color: {t.text_primary};
    font-size: 18px;
    font-weight: 700;
}}

QLabel#PageSubtitle {{
    color: {t.text_muted};
    font-size: 12px;
}}

QLabel#SectionTitle {{
    color: {t.text_primary};
    font-size: 14px;
    font-weight: 600;
}}

QLabel#MutedLabel {{
    color: {t.text_muted};
    font-size: 12px;
}}

QLabel#BadgeUnconfigured {{
    background-color: {t.bg_surface_subtle};
    color: {t.text_secondary};
    border: 1px solid {t.border_hairline};
    border-radius: 5px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 500;
}}

QLabel#BadgeActive {{
    background-color: {t.success_soft};
    color: {t.success};
    border-radius: 5px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
}}

/* 按钮层级 */
QPushButton {{
    background-color: {t.bg_surface};
    color: {t.text_primary};
    border: 1px solid {t.border_hairline};
    border-radius: 6px;
    padding: 5px 12px;
    font-weight: 500;
}}

QPushButton:hover {{
    background-color: {t.bg_surface_subtle};
    border-color: {t.border_strong};
}}

QPushButton:pressed {{
    background-color: {t.border_hairline};
}}

QPushButton:disabled {{
    background-color: {t.bg_surface_subtle};
    color: {t.text_muted};
    border-color: {t.border_hairline};
}}

QPushButton#PrimaryButton {{
    background-color: {t.accent};
    border: 1px solid {t.accent};
    color: {t.text_inverse};
    font-weight: 600;
}}

QPushButton#PrimaryButton:hover {{
    background-color: {t.accent_hover};
    border-color: {t.accent_hover};
}}

QPushButton#GhostButton {{
    background-color: transparent;
    border: 1px solid transparent;
    color: {t.text_secondary};
    padding: 4px 8px;
}}

QPushButton#GhostButton:hover {{
    background-color: {t.bg_surface_subtle};
    color: {t.text_primary};
}}

QPushButton#SegmentButton {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    color: {t.text_secondary};
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 500;
}}

QPushButton#SegmentButton:hover {{
    background-color: {t.bg_surface_subtle};
    color: {t.text_primary};
}}

QPushButton#SegmentButton:checked {{
    background-color: {t.bg_surface};
    border: 1px solid {t.border_hairline};
    color: {t.accent_text};
    font-weight: 600;
}}

QPushButton#SuccessButton {{
    background-color: {t.success_soft};
    border: 1px solid #BBF7D0;
    color: {t.success};
    font-weight: 600;
}}

QPushButton#SuccessButton:hover {{
    background-color: #DCFCE7;
}}

QPushButton#DangerButton {{
    background-color: {t.bg_surface};
    border: 1px solid #FECACA;
    color: {t.danger};
    font-weight: 500;
}}

QPushButton#DangerButton:hover {{
    background-color: {t.danger_soft};
}}

/* 输入框与选择器 */
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDateTimeEdit {{
    background-color: {t.bg_surface};
    color: {t.text_primary};
    border: 1px solid {t.border_hairline};
    border-radius: 6px;
    padding: 5px 10px;
    selection-background-color: {t.accent_soft};
    selection-color: {t.text_primary};
}}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDateTimeEdit:focus {{
    border-color: {t.accent};
}}

QLineEdit#SearchInput {{
    background-color: {t.bg_surface_subtle};
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 5px 10px;
}}

QLineEdit#SearchInput:focus {{
    background-color: {t.bg_surface};
    border-color: {t.accent};
}}

QComboBox::drop-down {{
    border: none;
    width: 22px;
}}

QComboBox QAbstractItemView {{
    background-color: {t.bg_surface};
    color: {t.text_primary};
    border: 1px solid {t.border_hairline};
    selection-background-color: {t.accent_soft};
    selection-color: {t.accent_text};
    outline: none;
}}

QListWidget, QScrollArea {{
    background-color: transparent;
    border: none;
    outline: none;
}}

QCheckBox {{
    spacing: 8px;
    color: {t.text_primary};
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {t.border_strong};
    background-color: {t.bg_surface};
}}

QCheckBox::indicator:checked {{
    background-color: {t.accent};
    border-color: {t.accent};
}}

/* 精致细滚动条 */
QScrollBar:vertical {{
    background: transparent;
    width: 7px;
    margin: 2px;
}}

QScrollBar::handle:vertical {{
    background: {t.scrollbar_thumb};
    min-height: 24px;
    border-radius: 3px;
}}

QScrollBar::handle:vertical:hover {{
    background: {t.scrollbar_hover};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QScrollBar:horizontal {{
    background: transparent;
    height: 7px;
    margin: 2px;
}}

QScrollBar::handle:horizontal {{
    background: {t.scrollbar_thumb};
    min-width: 24px;
    border-radius: 3px;
}}

QMenu {{
    background-color: {t.bg_surface};
    color: {t.text_primary};
    border: 1px solid {t.border_hairline};
    border-radius: 8px;
    padding: 4px;
}}

QMenu::item {{
    padding: 6px 16px;
    border-radius: 5px;
}}

QMenu::item:selected {{
    background-color: {t.accent_soft};
    color: {t.accent_text};
}}

QMenu::separator {{
    height: 1px;
    background: {t.border_hairline};
    margin: 4px 8px;
}}
"""


LIGHT_STYLESHEET = build_stylesheet(LIGHT_TOKENS)
DARK_STYLESHEET = build_stylesheet(DARK_TOKENS)
