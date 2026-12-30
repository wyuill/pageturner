"""Colours, fonts and the Qt style sheet.

The look follows the GOV.UK Design System (https://design-system.service.gov.uk): square buttons with a solid shadow line, strong status colours, a black header with a blue rule.

Status colours are only ever used for status, always together with an icon and a word.
GOLD / GOLD_HI / GOLD_DK are the *accent* colours (GOV.UK blue; the names are from an older look)."""
from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase

ASSETS = Path(__file__).resolve().parents[2] / "assets"
LOGO = ASSETS / "logo.webp"
LOGO_ICO = ASSETS / "logo.ico"
TICK = ASSETS / "tick.png"
CHEVRON, CHEVRON_UP = ASSETS / "chevron.png", ASSETS / "chevron_up.png"
BRAND = "#E8B04A"                 # the logo's gold, used for the word mark

# Source Sans 3 comes with PageTurner (assets/, SIL Open Font License): clear at small sizes, narrow enough for the Capture screen, and
# with letters that cannot be mistaken for each other (I, l, 1), which matters when checking text that was read
FONT = '"Source Sans 3", Arial, sans-serif'
FONT_FILES = sorted(ASSETS.glob("SourceSans3-*.ttf"))
FONT_SIZE = 12
BG = "#ffffff"
PANEL = "#ffffff"
PANEL2 = "#f3f2f1"
BORDER = "#b1b4b6"
TEXT = "#0b0c0c"
MUTED = "#505a5f"
GOLD = "#1d70b8"
GOLD_HI = "#003078"
GOLD_DK = "#5694ca"
INPUT_BG = "#ffffff"
VIEW_BG = "#f3f2f1"
HEADER_BG = "#0b0c0c"
HEADER_TEXT = "#ffffff"
HEADER_MUTED = "#b1b4b6"
HEADER_RULE = "#1d70b8"
TAB_ON = "#ffffff"
PRIMARY = "#00703c"
PRIMARY_HI = "#005a30"
PRIMARY_SHADOW = "#002d18"
ON_PRIMARY = "#ffffff"
BTN = "#f3f2f1"
BTN_HI = "#dbdad9"
BTN_SHADOW = "#929191"
BTN_BORDER = "#b1b4b6"
DISABLED = "#8f9497"
CHECKED_BG = "#1d70b8"
CHECKED_TEXT = "#ffffff"
TOAST_BG = "#0b0c0c"
TOAST_TEXT = "#ffffff"
TIP_BG = "#ffffff"
TIP_TEXT = "#0b0c0c"
HIT_HL = ("#00703c", "white")
MAYBE_HL = ("#ffdd00", "#0b0c0c")
SEARCH_C = "#1d70b8"
READ_C = "#1d70b8"
UNREAD_C = "#d4351c"
PICK_C = "#8e24aa"            # selected in the text, and the same words on the photo: no other mark is purple
# level -> (strong colour, tint, icon, word, text on strong colour)
LEVELS = {
    "problem": ("#d4351c", "#f4cdc6", "\u00d7", "Problem", "white"),
    "check": ("#f47738", "#fcd6c3", "\u26a0", "Check", "#0b0c0c"),
    "maybe": ("#ffdd00", "#fff7bf", "?", "Maybe", "#0b0c0c"),
    "ok": ("#00703c", "#cce2d8", "\u2713", "Good", "white"),
    "info": ("#1d70b8", "#d2e2f1", "\u25cf", "", "white"),
    "idle": ("#505a5f", "#e5e6e7", "\u25cf", "", "white"),
    "hit": ("#00703c", "#cce2d8", "\u2605", "Found", "white"),
}
# banner: level -> (background, text)
BANNER = {"problem": ("#d4351c", "white"), "check": ("#ffdd00", "#0b0c0c"), "info": ("#1d70b8", "white"),
        "ok": ("#00703c", "white"), "idle": ("#ffffff", "#0b0c0c"),
        "taking": ("#505a5f", "white")}
# names, by kind (checked for colour-blind readers against VIEW_BG; each kind also has its own shape)
KIND_C = {"person": "#257de0", "place": "#00a383", "org": "#e8590c", "date": "#7b2d8b", "tag": "#383f43"}
RADIUS = 0


def load_fonts(app):
    """Before the style sheet is set. If the files are missing, Arial is used."""
    for f in FONT_FILES:
        QFontDatabase.addApplicationFont(str(f))
    app.setFont(QFont(FONT.split(",")[0].strip('" '), FONT_SIZE))


def apply_palette(app):
    from PySide6.QtGui import QColor, QPalette
    pal = app.palette()
    for role, col in ((QPalette.ColorRole.Window, BG), (QPalette.ColorRole.Base, INPUT_BG), (QPalette.ColorRole.Text, TEXT),
                      (QPalette.ColorRole.WindowText, TEXT), (QPalette.ColorRole.Button, BTN), (QPalette.ColorRole.ButtonText, TEXT),
                      (QPalette.ColorRole.Highlight, GOLD), (QPalette.ColorRole.HighlightedText, "#ffffff"),
                      (QPalette.ColorRole.ToolTipBase, TIP_BG), (QPalette.ColorRole.ToolTipText, TIP_TEXT),
                      (QPalette.ColorRole.PlaceholderText, MUTED), (QPalette.ColorRole.Link, GOLD)):
        pal.setColor(role, QColor(col))
    app.setPalette(pal)


def level_color(level):
    return LEVELS.get(level, LEVELS["idle"])[0]


def level_tint(level):
    return LEVELS.get(level, LEVELS["idle"])[1]


def on(level):
    """Text colour to put on a level's strong colour."""
    return LEVELS.get(level, LEVELS["idle"])[4]


def _qss():
    r = RADIUS
    tick, chevron, chevron_up = TICK.as_posix(), CHEVRON.as_posix(), CHEVRON_UP.as_posix()
    return (f"""
* {{ font-family: {FONT}; font-size: 12pt; color: {TEXT}; }}
QMainWindow, QDialog, QWidget#root {{ background: {BG}; }}
QToolTip {{ background: {TIP_BG}; color: {TIP_TEXT}; border: 2px solid {TEXT}; padding: 8px; font-size: 11.5pt; }}
QFrame#panel {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: {r + 2}px; }}
QLabel#panelTitle {{ font-size: 13pt; font-weight: 700; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#info {{ color: {MUTED}; font-size: 11pt; }}
QFrame#header {{ background: {HEADER_BG}; border: none; border-bottom: 6px solid {HEADER_RULE}; }}
QFrame#header QLabel {{ color: {HEADER_TEXT}; }}
QFrame#header QLabel#muted {{ color: {HEADER_MUTED}; }}
QPushButton, QToolButton {{
    background: {BTN}; border: 1px solid {BTN_BORDER}; border-bottom: 3px solid {BTN_SHADOW}; border-radius: {r}px;
    padding: 6px 14px; min-height: 26px;
}}
QPushButton:hover, QToolButton:hover {{ background: {BTN_HI}; }}
QPushButton:pressed, QToolButton:pressed {{ border-bottom-width: 1px; padding-top: 8px; }}
QPushButton:disabled, QToolButton:disabled {{ color: {DISABLED}; background: {PANEL}; border: 1px dashed {DISABLED}; }}
QPushButton:checked, QToolButton:checked {{ background: {CHECKED_BG}; border-color: {GOLD}; border-bottom-color: {GOLD_HI}; color: {CHECKED_TEXT}; }}
QPushButton:checked:disabled {{ background: {BTN_HI}; border-color: {MUTED}; border-bottom-color: {MUTED}; color: {TEXT}; }}
QPushButton:focus, QToolButton:focus {{ outline: none; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}
QPushButton#primary {{
    background: {PRIMARY}; color: {ON_PRIMARY}; border: none; border-bottom: 3px solid {PRIMARY_SHADOW}; border-radius: {r}px;
    font-weight: 700; padding: 5px 18px 6px 18px; min-height: 28px;
}}
QPushButton#primary[big="true"] {{ font-size: 14pt; padding: 6px 20px; min-height: 35px; }}
QPushButton#primary:hover {{ background: {PRIMARY_HI}; }}
QPushButton#primary:disabled {{ background: {BORDER}; color: {MUTED}; }}
QPushButton#danger {{ background: {LEVELS['problem'][0]}; color: white; border: none; border-bottom: 3px solid #55150b; font-weight: 700; }}
QPushButton#good {{ background: {LEVELS['ok'][0]}; color: white; border: none; border-bottom: 3px solid #002d18; font-weight: 700; }}
QPushButton#good:hover {{ background: #005a30; }}
QPushButton#good:disabled {{ background: {BORDER}; color: {MUTED}; border-bottom-color: {BORDER}; }}
QPushButton#tab {{ background: transparent; border: none; border-bottom: 4px solid transparent; border-radius: 0;
                   padding: 10px 12px 8px 12px; color: {HEADER_MUTED}; font-weight: 700; }}
QPushButton#tab:hover {{ color: {HEADER_TEXT}; }}
QPushButton#tab:checked {{ color: {TAB_ON}; border-bottom-color: {TAB_ON}; background: transparent; }}
QPushButton#chip {{ border-radius: 0px; padding: 3px 10px; min-height: 22px; max-height: 22px; font-size: 11pt; font-weight: 700; border-bottom-width: 1px; }}
QPushButton#quiet {{ background: transparent; border: none; font-size: 11pt; padding: 2px 2px; min-height: 22px; }}
QPushButton#quiet:hover {{ background: {PANEL2}; text-decoration: underline; }}
QPushButton#quiet:disabled {{ color: {MUTED}; }}
QPushButton#link {{ background: transparent; border: none; color: {GOLD}; text-decoration: underline; padding: 0 4px; min-height: 0; }}
QPushButton#link:hover {{ color: {GOLD_HI}; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit {{
    background: {INPUT_BG}; border: 2px solid {TEXT}; border-radius: {r}px; padding: 5px;
    selection-background-color: {GOLD}; selection-color: white;
}}
QTextBrowser, QListView, QListWidget {{
    background: {INPUT_BG}; border: 1px solid {BORDER}; border-radius: {r}px; padding: 4px;
    selection-background-color: {GOLD}; selection-color: white;
}}
QComboBox {{ combobox-popup: 0; padding: 5px 34px 5px 8px; min-height: 22px; }}
QComboBox:focus, QComboBox:on {{ padding: 4px 33px 4px 7px; }}
QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; width: 32px; border: none; background: transparent; }}
QComboBox::down-arrow {{ image: url({chevron}); width: 16px; height: 16px; }}
QComboBox QLineEdit, QComboBox QLineEdit:focus {{ border: none; padding: 0; background: transparent; }}
QComboBox QAbstractItemView {{ background: {INPUT_BG}; border: 2px solid {TEXT}; outline: none; padding: 0;
    selection-background-color: {GOLD}; selection-color: white; }}
QComboBox QAbstractItemView::item {{ min-height: 32px; padding: 0 8px; }}
QComboBox QAbstractItemView::item:selected {{ background: {GOLD}; color: white; }}
QSpinBox, QDoubleSpinBox {{ min-height: 24px; padding-right: 30px; }}
QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: padding; width: 28px; background: {PANEL2}; border: none; border-left: 2px solid {TEXT}; }}
QSpinBox::up-button, QDoubleSpinBox::up-button {{ subcontrol-position: top right; border-bottom: 1px solid {TEXT}; }}
QSpinBox::down-button, QDoubleSpinBox::down-button {{ subcontrol-position: bottom right; }}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover, QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{ background: {BTN_HI}; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url({chevron_up}); width: 11px; height: 11px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url({chevron}); width: 11px; height: 11px; }}
QComboBox#book {{ font-size: 14pt; font-weight: 700; min-width: 130px; }}
QLabel#bookLabel {{ font-size: 14pt; font-weight: 700; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {{ border: 3px solid #ffdd00; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{ color: {DISABLED}; background: {PANEL}; border: 1px dashed {DISABLED}; }}
QLineEdit QToolButton, QLineEdit QToolButton:hover {{ background: transparent; border: none; padding: 0; min-height: 0; }}
QLineEdit#wrong {{ border: 3px solid {LEVELS['problem'][0]}; }}
QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: {r}px; top: -1px; background: {PANEL}; }}
QTabBar::tab {{ background: transparent; padding: 8px 14px; color: {MUTED}; border-bottom: 4px solid transparent; }}
QTabBar::tab:selected {{ color: {TEXT}; font-weight: 700; border-bottom-color: {GOLD}; }}
QMenu {{ background: {PANEL}; border: 1px solid {BORDER}; padding: 6px; }}
QMenu::item {{ padding: 8px 22px 8px 12px; }}
QMenu::item:selected {{ background: {CHECKED_BG}; color: {CHECKED_TEXT}; }}
QMenu::item:disabled {{ color: {MUTED}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 8px; }}
QSplitter::handle {{ background: transparent; }}
QSplitter::handle:hover {{ background: {GOLD_DK}; }}
QScrollBar:horizontal {{ height: 10px; background: transparent; }}
QScrollBar:vertical {{ width: 10px; background: transparent; }}
QScrollBar::handle {{ background: {BORDER}; border-radius: {min(r, 5)}px; min-width: 30px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QCheckBox {{ spacing: 10px; }}
QCheckBox::indicator {{ width: 20px; height: 20px; border: 2px solid {TEXT}; border-radius: {min(r, 5)}px; background: {INPUT_BG}; }}
QCheckBox::indicator:hover {{ border-color: {GOLD}; }}
QCheckBox::indicator:checked {{ background: {GOLD}; border-color: {GOLD}; image: url({tick}); }}
QProgressBar {{ background: {INPUT_BG}; border: none; border-radius: 3px; max-height: 6px; }}
QProgressBar::chunk {{ background: {GOLD}; border-radius: 3px; }}
""" + _qss_govuk())


def _qss_govuk():
    """On top of the rules above: as on a GOV.UK page, areas are set apart by space, a heading and a
    plain thin outline, and buttons are flat with only the shadow line under them."""
    return f"""
QFrame#panel {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 0; }}
QFrame#toolbar {{ background: {PANEL2}; border: none; }}
QLabel#panelTitle {{ font-size: 14pt; }}
QPushButton, QToolButton {{ border: none; border-bottom: 2px solid {BTN_SHADOW}; min-height: 28px; }}
QPushButton:pressed, QToolButton:pressed {{ border-bottom-width: 0; }}
QPushButton:disabled, QToolButton:disabled {{ color: {DISABLED}; background: {PANEL2}; border: none; border-bottom: 2px solid {BTN_HI}; }}
QPushButton:checked, QToolButton:checked {{ border-bottom: 2px solid {GOLD_HI}; }}
QFrame#toolbar QPushButton, QFrame#toolbar QToolButton {{ background: {BTN_HI}; }}
QFrame#toolbar QPushButton:hover, QFrame#toolbar QToolButton:hover {{ background: {BORDER}; }}
QFrame#toolbar QPushButton:checked {{ background: {CHECKED_BG}; }}
QFrame#toolbar QPushButton:disabled, QFrame#toolbar QToolButton:disabled {{ background: {PANEL2}; }}
QFrame#toolbar QPushButton#primary {{ background: {PRIMARY}; border-bottom: 3px solid {PRIMARY_SHADOW}; }}
QFrame#toolbar QPushButton#primary:hover {{ background: {PRIMARY_HI}; }}
QFrame#header QToolButton#headerbtn, QFrame#header QPushButton#headerbtn {{ background: transparent; border: none; }}
QFrame#header QToolButton#headerbtn:hover, QFrame#header QPushButton#headerbtn:hover {{ background: #383f43; }}
QPushButton#primary {{ border-bottom: 3px solid {PRIMARY_SHADOW}; }}
QPushButton#good {{ border-bottom: 3px solid #002d18; }}
QPushButton#danger {{ border-bottom: 3px solid #55150b; }}
QPushButton#chip {{ border-bottom: 2px solid {BTN_SHADOW}; }}
QPushButton#quiet, QPushButton#quiet:disabled {{ border: none; background: transparent; }}
QPushButton#quiet:hover {{ background: {PANEL2}; }}
QPushButton#tab {{ border: none; border-bottom: 4px solid transparent; }}
QPushButton#tab:checked {{ border-bottom: 4px solid {TAB_ON}; }}
QPushButton#link {{ border: none; }}
QFrame#panel QTextBrowser, QFrame#panel QListWidget {{ border: 1px solid {BORDER}; }}
QTabWidget::pane {{ border: none; border-top: 1px solid {BORDER}; }}
QProgressBar, QProgressBar::chunk {{ border-radius: 0; }}
QPushButton#select, QPushButton#select:hover, QPushButton#select:pressed {{ background: {INPUT_BG}; border: 2px solid {TEXT}; padding: 5px 34px 5px 8px;
    min-height: 22px; text-align: left; }}
QPushButton#select:focus {{ border: 3px solid #ffdd00; padding: 4px 33px 4px 7px; }}
QPushButton#card {{ background: {PANEL}; border: 2px solid {BORDER}; border-bottom: 5px solid {GOLD}; text-align: left; padding: 0; }}
QPushButton#card[across="false"] {{ min-height: 185px; }}
QPushButton#card:hover {{ background: {PANEL2}; border-color: {GOLD}; }}
QPushButton#card:pressed {{ background: {BTN_HI}; }}
QPushButton#card:disabled {{ background: {PANEL2}; border: 2px solid {BTN_HI}; border-bottom: 5px solid {BTN_HI}; }}
QFrame#toolbar QSpinBox:disabled {{ background: transparent; border: none; }}
"""


QSS = _qss()
