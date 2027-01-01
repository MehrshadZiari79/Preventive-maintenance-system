"""
Colours, fonts and the Qt style sheet.  The colours are the program's own
(utils/theme.py) - same navy sidebar, same accents - with a dark variant.
"""

from __future__ import annotations

from utils import theme as T

LIGHT = {
    "bg": "#F3F6FB", "surface": T.WHITE, "surface_alt": T.SURFACE_ALT, "border": T.BORDER,
    "border_strong": T.BORDER_STRONG, "text": T.TEXT_DARK, "muted": T.TEXT_MUTED,
    "accent": T.ACCENT, "accent_soft": T.ACCENT_SOFT, "navy": T.NAVY, "navy_light": T.NAVY_LIGHT,
    "navy_dark": T.NAVY_DARK, "header": T.WHITE, "row_hover": "#EEF3FB", "selection": "#DCE8FF",
    "input": T.WHITE, "grid": "#E5E9EF",
}
DARK = {
    "bg": "#0F172A", "surface": "#162033", "surface_alt": "#1B263B", "border": "#26344D",
    "border_strong": "#33476A", "text": "#E5EAF2", "muted": "#94A3B8",
    "accent": "#60A5FA", "accent_soft": "#1E3A5F", "navy": T.NAVY_DARK, "navy_light": T.NAVY_LIGHT,
    "navy_dark": "#0B1322", "header": "#131C2E", "row_hover": "#1F2C44", "selection": "#25426B",
    "input": "#101A2B", "grid": "#22304A",
}

# KPI accents, same as the Tk dashboard
KPI = {
    "purple": "#7C3AED", "teal": "#0D9488", "green": T.SUCCESS, "blue": T.ACCENT,
    "navy": T.NAVY, "red": T.RED, "orange": T.WARNING,
}

# status badge: (text colour, background) light / dark
BADGES = {
    "PENDING_APPROVAL": ("#B45309", "#FFF5E6", "#FBBF24", "#3A2A0E"),
    "FINISH_REQUESTED": ("#B45309", "#FFF5E6", "#FBBF24", "#3A2A0E"),
    "PENDING": ("#475569", "#EEF2F6", "#CBD5E1", "#26344D"),
    "IN_PROGRESS": ("#1D4ED8", "#E8F0FF", "#93C5FD", "#1E3A5F"),
    "COMPLETED": ("#15803D", "#EAF7EF", "#86EFAC", "#14352A"),
    "APPROVED": ("#15803D", "#EAF7EF", "#86EFAC", "#14352A"),
    "REJECTED": ("#B91C1C", "#FDEDED", "#FCA5A5", "#3B1A1F"),
}

FONT_FAMILIES = ["Tahoma", "Vazirmatn", "Segoe UI"]


# generic pill colours for the list pages: (text, background) light / dark
TONES = {
    "green": ("#15803D", "#EAF7EF", "#86EFAC", "#14352A"),
    "red": ("#B91C1C", "#FDEDED", "#FCA5A5", "#3B1A1F"),
    "orange": ("#B45309", "#FFF5E6", "#FBBF24", "#3A2A0E"),
    "blue": ("#1D4ED8", "#E8F0FF", "#93C5FD", "#1E3A5F"),
    "purple": ("#6D28D9", "#F1ECFF", "#C4B5FD", "#2E2350"),
    "gray": ("#475569", "#EEF2F6", "#CBD5E1", "#26344D"),
}


def tone_colors(tone, dark):
    if tone in BADGES:
        return badge(tone, dark)
    fg, bg, dfg, dbg = TONES.get(tone, TONES["gray"])
    return (dfg, dbg) if dark else (fg, bg)


def badge(status, dark):
    fg, bg, dfg, dbg = BADGES.get(status, BADGES["PENDING"])
    return (dfg, dbg) if dark else (fg, bg)


def _arrow_image(color: str) -> str:
    """A small ▾ picture for the drop-down button of every combo box.
    Without a picture, Windows drew no arrow on the styled combo boxes, so
    lists like «دسته‌بندی» / «موقعیت» looked like plain text fields."""
    import os
    import tempfile
    try:
        from PySide6.QtCore import QPointF, Qt as _Qt
        from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPixmap, QPolygonF
        if QGuiApplication.instance() is None:
            return ""
        path = os.path.join(tempfile.gettempdir(), f"pm_qt_arrow_{color.strip('#')}.png")
        if not os.path.exists(path):
            pix = QPixmap(20, 20)
            pix.fill(_Qt.transparent)
            painter = QPainter(pix)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(_Qt.NoPen)
            painter.setBrush(QColor(color))
            painter.drawPolygon(QPolygonF([QPointF(3, 6), QPointF(17, 6), QPointF(10, 15)]))
            painter.end()
            pix.save(path, "PNG")
        return path.replace("\\", "/")
    except Exception:
        return ""


def stylesheet(c: dict) -> str:
    image = _arrow_image(c.get("muted") or c["text"])
    arrow = f"image: url({image});" if image else ""
    return f"""
QWidget {{ color: {c['text']}; font-size: 9pt; }}
QMainWindow, #page, QDialog {{ background: {c['bg']}; }}
#sidebar {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {c['navy']}, stop:1 {c['navy_dark']}); }}
#sidebar QLabel {{ color: #FFFFFF; background: transparent; }}
#sidebarTitle {{ font-size: 13pt; font-weight: bold; }}
#sidebarSub {{ color: #AFC0DA; font-size: 8pt; }}
#navSection {{ color: #8FA3C4; font-size: 8pt; font-weight: bold; padding: 10px 18px 2px 18px; }}
QPushButton#nav {{
    color: #C9D5EA; background: transparent; border: none; text-align: right;
    padding: 10px 16px; margin: 1px 10px; font-size: 9.5pt; border-radius: 10px;
}}
QPushButton#nav:hover {{ background: rgba(255,255,255,0.08); color: #FFFFFF; }}
QPushButton#nav:checked {{
    background: qlineargradient(x1:1, y1:0, x2:0, y2:0, stop:0 #3B82F6, stop:1 #2563EB);
    color: #FFFFFF; font-weight: bold;
}}
#userCard {{ background: {c['navy_dark']}; border-top: 1px solid #2C3E6B; }}
QPushButton#logout {{ color: #FCA5A5; background: transparent; border: none; padding: 6px; text-align: right; }}
QPushButton#logout:hover {{ color: #FFFFFF; }}

#topbar {{ background: {c['header']}; border-bottom: 1px solid {c['border']}; }}
#topbar QLabel {{ color: {c['muted']}; }}
QPushButton#searchBox {{
    background: {c['bg']}; color: {c['muted']}; border: 1px solid {c['border']};
    border-radius: 8px; padding: 6px 12px; text-align: right; min-width: 260px;
}}
QPushButton#searchBox:hover {{ border-color: {c['accent']}; }}
QToolButton#topIcon {{
    background: transparent; border: none; border-radius: 8px; padding: 6px; font-size: 13pt;
    color: {c['text']};
}}
QToolButton#topIcon:hover {{ background: {c['accent_soft']}; }}

#pageHeader {{ background: {c['header']}; border-bottom: 1px solid {c['border']}; }}
#pageTitle {{ font-size: 15pt; font-weight: bold; color: {c['text']}; }}
#pageSub, #muted {{ color: {c['muted']}; }}
#sectionTitle {{ font-size: 11.5pt; font-weight: bold; }}
#filterLabel {{ color: {c['muted']}; font-size: 8.5pt; font-weight: bold; }}
#countLabel {{ font-weight: bold; color: {c['accent']}; }}
QCheckBox {{ spacing: 6px; }}
#formLabel {{ color: {c['text']}; font-weight: bold; }}
#formError {{ color: #B91C1C; background: #FDEDED; border-radius: 8px; padding: 8px 10px; font-weight: bold; }}
QLineEdit[bad="true"], QComboBox[bad="true"], QPlainTextEdit[bad="true"] {{ border: 2px solid #DC2626; }}
QPlainTextEdit {{ background: {c['input']}; border: 1px solid {c['border_strong']}; border-radius: 9px; padding: 6px; }}
QPlainTextEdit:focus {{ border: 1px solid {c['accent']}; }}
QToolButton {{ background: {c['surface']}; border: 1px solid {c['border_strong']}; border-radius: 8px; padding: 5px 8px; }}
QToolButton:hover {{ border-color: {c['accent']}; }}
QToolButton#exportButton {{ padding: 6px 14px; }}
QToolButton#exportButton::menu-indicator {{ image: none; width: 0; }}
QPushButton#dangerSoft {{ color: #B91C1C; border-color: #FCA5A5; }}
QPushButton#success {{ background: {T.SUCCESS}; color: #FFFFFF; border: none; font-weight: bold; font-size: 11pt; }}
QPushButton#success:hover {{ background: #15803D; color: #FFFFFF; }}
#popupHead {{ background: {c['navy']}; }}
#popupHead QLabel {{ background: transparent; }}
QPushButton#dangerSoft:hover {{ background: #FDEDED; }}
#calendar {{ background: {c['surface']}; border: 1px solid {c['border_strong']}; border-radius: 10px; }}
QPushButton#calDay {{ padding: 0; border-radius: 6px; border: none; background: transparent; }}
QPushButton#calDay:hover {{ background: {c['accent_soft']}; }}
QPushButton#calDay[mark="today"] {{ border: 1px solid {c['accent']}; font-weight: bold; }}
QPushButton#calDay[mark="selected"] {{ background: {c['accent']}; color: #FFFFFF; font-weight: bold; }}
QMenu {{ background: {c['surface']}; border: 1px solid {c['border_strong']}; padding: 4px; }}
QMenu::item {{ padding: 7px 22px; border-radius: 6px; }}
QMenu::item:selected {{ background: {c['selection']}; color: {c['text']}; }}
QMenu::item:disabled {{ color: {c['muted']}; }}
QTabWidget::pane {{ border: 1px solid {c['border']}; border-radius: 10px; background: {c['surface']}; top: -1px; }}
QTabBar::tab {{ background: transparent; padding: 9px 18px; margin: 0 2px; border: none; color: {c['muted']}; font-weight: bold; }}
QTabBar::tab:selected {{ color: {c['accent']}; border-bottom: 3px solid {c['accent']}; }}
QListWidget::indicator, QCheckBox::indicator {{ width: 16px; height: 16px; }}
QPushButton:disabled {{ color: {c['muted']}; border-color: {c['border']}; }}

#card {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 16px; }}
#card:hover {{ border: 1px solid {c['border_strong']}; }}
#hero {{ border-radius: 18px;
    background: qlineargradient(x1:1, y1:0, x2:0, y2:1, stop:0 {c['navy']}, stop:0.55 {c['navy_light']}, stop:1 #2563EB); }}
#hero QLabel {{ color: #FFFFFF; background: transparent; }}
#heroSub {{ color: #C7D7F5; }}
#kpiValue {{ font-size: 26pt; font-weight: bold; }}
#kpiTitle {{ font-size: 9.5pt; font-weight: bold; }}

QPushButton {{
    background: {c['surface']}; color: {c['text']}; border: 1px solid {c['border_strong']};
    border-radius: 9px; padding: 7px 16px;
}}
QPushButton:hover {{ border-color: {c['accent']}; color: {c['accent']}; }}
QPushButton#primary {{ background: qlineargradient(x1:1, y1:0, x2:0, y2:0, stop:0 {c['navy_light']}, stop:1 #2563EB);
    color: #FFFFFF; border: none; font-weight: bold; }}
QPushButton#primary:hover {{ background: #2563EB; color: #FFFFFF; }}
QPushButton#primary:pressed {{ background: {c['navy']}; }}
QPushButton#danger {{ background: {T.RED}; color: #FFFFFF; border: none; font-weight: bold; }}

QTextEdit {{ background: {c['input']}; border: 1px solid {c['border_strong']}; border-radius: 9px; padding: 6px; }}
QLineEdit, QComboBox {{
    background: {c['input']}; border: 1px solid {c['border_strong']}; border-radius: 7px;
    padding: 6px 10px; selection-background-color: {c['accent']};
}}
QLineEdit:focus, QComboBox:focus {{ border: 1px solid {c['accent']}; }}
QComboBox::drop-down {{ border: none; width: 28px; }}
QComboBox::down-arrow {{ {arrow} width: 10px; height: 10px; }}
QChartView {{ background: transparent; border: none; }}
QComboBox QAbstractItemView {{ background: {c['surface']}; selection-background-color: {c['selection']};
    selection-color: {c['text']}; border: 1px solid {c['border']}; }}

QTableView {{
    background: {c['surface']}; alternate-background-color: {c['surface_alt']};
    border: 1px solid {c['border']}; border-radius: 14px; gridline-color: transparent;
    selection-background-color: {c['selection']}; selection-color: {c['text']};
}}
QTableView::item {{ padding: 4px 8px; border: none; }}
QTableView::item:hover {{ background: {c['row_hover']}; }}
QHeaderView::section {{
    background: {c['surface']}; color: {c['muted']}; border: none;
    border-bottom: 2px solid {c['border']}; padding: 10px 8px; font-weight: bold;
}}
QListWidget {{ background: {c['surface']}; border: none; outline: none; }}
QListWidget::item {{ padding: 8px 10px; border-radius: 6px; }}
QListWidget::item:selected {{ background: {c['selection']}; color: {c['text']}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {c['border_strong']}; border-radius: 4px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {c['border_strong']}; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollArea {{ border: none; background: transparent; }}
QToolTip {{ background: {c['navy']}; color: #FFFFFF; border: none; padding: 5px; }}
#palette {{ background: {c['surface']}; border: 1px solid {c['border_strong']}; border-radius: 12px; }}
#paletteInput {{ font-size: 12pt; padding: 10px 14px; border-radius: 9px; }}
""" + (_DARK_EXTRA.format(bg=c["bg"]) if c.get("bg") == "#0F172A" else "")


# dark mode: the inside of scroll areas (report tabs, form bodies) took the
# light default window colour, so the light text on it could not be read
_DARK_EXTRA = """
QScrollArea > #qt_scrollarea_viewport {{ background: {bg}; }}
QScrollArea > #qt_scrollarea_viewport > QWidget {{ background: transparent; }}
"""
