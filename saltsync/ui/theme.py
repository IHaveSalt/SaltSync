"""Colour themes and the one style sheet built from them."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QByteArray, QObject, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from ..paths import ASSETS


@dataclass(frozen=True)
class Theme:
    name: str
    base: str          # window
    glow: str          # soft light in two corners of the window
    panel: str
    raised: str        # inputs, hovered rows
    line: str
    text: str
    soft: str          # secondary text
    faint: str         # empty ticks and bars
    accent: str
    on_accent: str
    good: str
    warn: str


THEMES = {
    "salt": Theme("Salt", "#1a1b1d", "#474b50", "#27282b", "#34363a", "#4a4d52",
                  "#f4f5f6", "#b0b3b8", "#54575c", "#f3f4f6", "#17181a", "#8fd6a8", "#f0b978"),
    "midnight": Theme("Midnight", "#111319", "#20242e", "#1a1d25", "#252934", "#363b49",
                      "#eceef3", "#a9afbd", "#434959", "#ff9a52", "#1d0f04", "#7fd8a3", "#ffc46b"),
    "paper": Theme("Paper", "#eceef1", "#ffffff", "#fbfcfd", "#e9ecf0", "#c3c8d0",
                   "#17191d", "#545a65", "#bcc2cb", "#1f4fc4", "#ffffff", "#1c7a45", "#9a5200"),
}


class _Current(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.key = "salt"

    @property
    def t(self) -> Theme:
        return THEMES[self.key]

    def use(self, key: str):
        self.key = key if key in THEMES else "salt"
        self.changed.emit()


current = _Current()


def color(role: str, alpha: int = 255) -> QColor:
    c = QColor(getattr(current.t, role))
    c.setAlpha(alpha)
    return c


def load_fonts():
    for path in sorted((ASSETS / "fonts").glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(path))


def font(size: float, weight=QFont.Weight.Normal) -> QFont:
    f = QFont("IBM Plex Sans")
    f.setPixelSize(round(size))
    f.setWeight(weight)
    return f


_SALT = (ASSETS / "salt.svg").read_text(encoding="utf-8")


def salt(painter: QPainter, rect: QRectF, colour: QColor):
    """Draw the thumbs-up man as line art in any colour."""
    svg = _SALT.replace("#000000", colour.name(), 1)
    renderer = QSvgRenderer(QByteArray(svg.encode()))
    renderer.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
    renderer.render(painter, rect)


def app_icon() -> QIcon:
    renderer = QSvgRenderer(str(ASSETS / "icon.svg"))
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        image = QImage(QSize(size, size), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(0)
        painter = QPainter(image)
        renderer.render(painter)
        painter.end()
        icon.addPixmap(QPixmap.fromImage(image))
    return icon


_ICONS = {
    "settings": '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2.2"/><circle cx="9" cy="17" r="2.2"/>',
    "theme": '<circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 0 1 0 16z" fill="{c}"/>',
    "folder": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "more": '<g fill="{c}" stroke="none"><circle cx="5" cy="12" r="1.7"/><circle cx="12" cy="12" r="1.7"/><circle cx="19" cy="12" r="1.7"/></g>',
}


def icon(name: str, role="text", size=20) -> QIcon:
    c = getattr(current.t, role)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{c}" '
           f'stroke-width="1.8" stroke-linecap="round">{_ICONS[name].replace("{c}", c)}</svg>')
    image = QImage(size * 2, size * 2, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    pixmap = QPixmap.fromImage(image)
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)


def style() -> str:
    t = current.t
    chevron = (ASSETS / f"chevron-{'dark' if QColor(t.base).lightness() > 128 else 'light'}.svg"
               ).as_posix()
    return f"""
* {{ font-family: "IBM Plex Sans"; font-size: 14px; color: {t.text}; }}
QMainWindow, QDialog {{ background: {t.base}; }}
QLabel, QCheckBox {{ background: transparent; }}
#panel {{ background: {t.panel}; border: 1px solid {t.line}; border-radius: 12px; }}
#soft {{ color: {t.soft}; }}
#small {{ color: {t.soft}; font-size: 13px; }}
#warn {{ color: {t.warn}; }}
#brand {{ font-size: 20px; font-weight: 600; }}
#title {{ font-size: 21px; font-weight: 600; }}
#heading {{ font-size: 16px; font-weight: 600; }}
#banner {{ background: {t.raised}; border-bottom: 1px solid {t.line}; }}
#rule {{ background: {t.line}; }}

QLineEdit, QComboBox {{ background: {t.raised}; border: 1px solid {t.line}; border-radius: 8px;
  padding: 0 12px; min-height: 38px; selection-background-color: {t.accent};
  selection-color: {t.on_accent}; }}
QLineEdit#link {{ min-height: 0; font-size: 15px; background: {t.panel}; }}
QLineEdit:focus, QComboBox:focus, QPushButton:focus, QToolButton:focus, QListView:focus
  {{ border: 1px solid {t.accent}; }}
QComboBox::drop-down {{ border: none; width: 30px; }}
QComboBox::down-arrow {{ image: url("{chevron}"); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {t.raised}; border: 1px solid {t.line}; outline: 0;
  selection-background-color: {t.accent}; selection-color: {t.on_accent}; padding: 4px; }}

QPushButton {{ background: {t.raised}; border: 1px solid {t.line}; border-radius: 8px;
  padding: 0 14px; min-height: 34px; }}
QPushButton:hover, QToolButton:hover {{ border-color: {t.soft}; }}
QPushButton:pressed {{ background: {t.line}; }}
QPushButton:disabled {{ color: {t.soft}; background: transparent; }}
QPushButton#primary {{ background: {t.accent}; color: {t.on_accent}; border: 1px solid {t.accent};
  font-size: 15px; font-weight: 600; min-height: 46px; border-radius: 8px; }}
QPushButton#primary:hover {{ background: {QColor(t.accent).darker(108).name()}; }}
QPushButton#primary:focus {{ border: 2px solid {t.text if t.accent != "#f3f4f6" else "#8b8f95"}; }}
QPushButton#primary:disabled {{ background: {t.raised}; color: {t.soft}; border-color: {t.line}; }}
QPushButton#text {{ background: transparent; border: 1px solid transparent; padding: 0 2px;
  min-height: 24px; text-align: left; text-decoration: underline; }}
QPushButton#text:hover {{ color: {t.soft}; }}
QPushButton#text:focus {{ border-color: {t.accent}; }}
QPushButton#segment {{ background: transparent; border: 1px solid transparent; border-radius: 6px;
  min-height: 38px; padding: 0 20px; color: {t.soft}; }}
QPushButton#segment:checked {{ background: {t.accent}; color: {t.on_accent}; font-weight: 600; }}
QPushButton#segment:focus {{ border-color: {t.soft}; }}
QPushButton#tab {{ background: transparent; border: none; border-bottom: 2px solid transparent;
  border-radius: 0; min-height: 46px; padding: 0 4px; margin-right: 18px; color: {t.soft}; }}
QPushButton#tab:hover {{ color: {t.text}; }}
QPushButton#tab:checked {{ color: {t.text}; border-bottom-color: {t.accent}; }}
QPushButton#tab:focus {{ color: {t.text}; border-bottom-color: {t.soft}; }}
QToolButton {{ background: transparent; border: 1px solid {t.line}; border-radius: 8px;
  min-width: 36px; min-height: 36px; }}
QLineEdit QToolButton {{ min-width: 0; min-height: 0; border: none; }}
QToolButton::menu-indicator {{ image: none; }}

QMenu {{ background: {t.raised}; border: 1px solid {t.line}; padding: 5px; }}
QMenu::item {{ padding: 8px 22px; border-radius: 5px; }}
QMenu::item:selected {{ background: {t.accent}; color: {t.on_accent}; }}
QMenu::item:disabled {{ color: {t.soft}; }}
QMenu::separator {{ height: 1px; background: {t.line}; margin: 4px 8px; }}
QToolTip {{ background: {t.raised}; color: {t.text}; border: 1px solid {t.line}; padding: 5px; }}
QListView, QTreeWidget, QScrollArea, #page {{ background: transparent; border: 1px solid transparent; outline: 0; }}
QTreeWidget::item {{ min-height: 34px; padding: 0 4px; }}
QTreeWidget::item:hover, QTreeWidget::item:selected {{ background: {t.raised}; color: {t.text}; }}
QTreeWidget {{ border: 1px solid {t.line}; border-radius: 8px; padding: 6px; }}
QTreeWidget::indicator {{ width: 18px; height: 18px; border: 1px solid {t.soft}; border-radius: 4px; background: {t.raised}; }}
QTreeWidget::indicator:checked, QTreeWidget::indicator:indeterminate {{ background: {t.accent}; border-color: {t.accent}; }}
QTreeWidget::indicator:checked {{ image: url("{(ASSETS / ("tick-light.svg" if QColor(t.on_accent).lightness() > 128 else "tick-dark.svg")).as_posix()}"); }}
QCheckBox {{ spacing: 10px; min-height: 28px; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border: 1px solid {t.soft}; border-radius: 4px;
  background: {t.raised}; }}
QCheckBox::indicator:checked {{ background: {t.accent}; border-color: {t.accent};
  image: url("{(ASSETS / ("tick-light.svg" if QColor(t.on_accent).lightness() > 128 else "tick-dark.svg")).as_posix()}"); }}
QCheckBox:focus {{ text-decoration: underline; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {t.faint}; border-radius: 4px; min-height: 36px; }}
QScrollBar::handle:vertical:hover {{ background: {t.soft}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
"""
