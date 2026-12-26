"""Colours, fonts and the Qt style sheet.

Two looks, chosen in Settings > General (applies after a restart):
  govuk  light, in the style of the GOV.UK Design System (https://design-system.service.gov.uk): plain Arial
         type, square buttons with a solid shadow line, strong status colours, a black header with a blue rule
  dark   charcoal with the logo's gold as the accent

Call use(name) before any other ui module is imported: other modules read the values below at import time.
Status colours are only ever used for status, always together with an icon and a word.
GOLD / GOLD_HI / GOLD_DK are the *accent* colours (gold in the dark look, GOV.UK blue in the light look)."""
from pathlib import Path

ASSETS = Path(__file__).resolve().parent.parent / "assets"
LOGO = ASSETS / "logo.webp"
LOGO_ICO = ASSETS / "logo.ico"
TICK = ASSETS / "tick.png"
BRAND = "#E8B04A"                 # the logo's gold, used for the word mark in both looks
NAMES = {"govuk": "Light (GOV.UK style)", "dark": "Dark with gold"}

THEMES = {
    "dark": dict(
        FONT='"Segoe UI", "Inter", sans-serif', DARK=True,
        BG="#141518", PANEL="#1d1f23", PANEL2="#25282d", BORDER="#3a3e45", TEXT="#ECEDEF", MUTED="#9aa0a6",
        GOLD="#E8B04A", GOLD_HI="#F2C46B", GOLD_DK="#9c7226", INPUT_BG="#121316", VIEW_BG="#0e0f11",
        HEADER_BG="#101114", HEADER_TEXT="#ECEDEF", HEADER_MUTED="#9aa0a6", HEADER_RULE="#33363c", TAB_ON="#F2C46B",
        PRIMARY="#E8B04A", PRIMARY_HI="#F2C46B", PRIMARY_SHADOW="#9c7226", ON_PRIMARY="#17130a",
        BTN="#2a2d33", BTN_HI="#33363d", BTN_SHADOW="#15161a", BTN_BORDER="#4a4e56", DISABLED="#5d6168",
        CHECKED_BG="#3a3020", CHECKED_TEXT="#F2C46B",
        TOAST_BG="#2b2e34", TOAST_TEXT="#ECEDEF", TIP_BG="#2b2e34", TIP_TEXT="#ECEDEF",
        HIT_HL=("#1f6b46", "white"), MAYBE_HL=("#F2D03B", "#111"), SEARCH_C="#00d4ff", READ_C="#4C9AFF", UNREAD_C="#E5484D",
        # level -> (strong colour, tint, icon, word, text on strong colour)
        LEVELS={
            "problem": ("#E5484D", "#3b1517", "\u00d7", "Problem", "white"),
            "check": ("#F5A524", "#3a2a0c", "\u26a0", "Check", "#111"),
            # a possible word-list match: worth a look, but nothing to fix (yellow, not the orange of a warning)
            "maybe": ("#F2D03B", "#37320f", "?", "Maybe", "#111"),
            "ok": ("#3DD68C", "#10301f", "\u2713", "Good", "#111"),
            "info": ("#4C9AFF", "#13263f", "\u25cf", "", "white"),
            "idle": ("#9aa0a6", "#25282d", "\u25cf", "", "#111"),
            "hit": ("#3DD68C", "#10301f", "\u2605", "Found", "#111"),
        },
        # banner: level -> (background, text)
        BANNER={"problem": ("#E5484D", "white"), "check": ("#F5A524", "#111"), "info": ("#13263f", "#ECEDEF"),
                "ok": ("#1f6b46", "white"), "idle": ("#25282d", "#ECEDEF"),
                "taking": ("#4a4e56", "white")},
        # names, by kind (checked for colour-blind readers against VIEW_BG; each kind also has its own shape)
        KIND_C={"person": "#338ced", "place": "#00a888", "org": "#d28e05", "date": "#c04fb8"},
        RADIUS=8,
    ),
    "govuk": dict(
        FONT='Arial, "Helvetica Neue", sans-serif', DARK=False,
        BG="#ffffff", PANEL="#ffffff", PANEL2="#f3f2f1", BORDER="#b1b4b6", TEXT="#0b0c0c", MUTED="#505a5f",
        GOLD="#1d70b8", GOLD_HI="#003078", GOLD_DK="#5694ca", INPUT_BG="#ffffff", VIEW_BG="#f3f2f1",
        HEADER_BG="#0b0c0c", HEADER_TEXT="#ffffff", HEADER_MUTED="#b1b4b6", HEADER_RULE="#1d70b8", TAB_ON="#ffffff",
        PRIMARY="#00703c", PRIMARY_HI="#005a30", PRIMARY_SHADOW="#002d18", ON_PRIMARY="#ffffff",
        BTN="#f3f2f1", BTN_HI="#dbdad9", BTN_SHADOW="#929191", BTN_BORDER="#b1b4b6", DISABLED="#8f9497",
        CHECKED_BG="#1d70b8", CHECKED_TEXT="#ffffff",
        TOAST_BG="#0b0c0c", TOAST_TEXT="#ffffff", TIP_BG="#ffffff", TIP_TEXT="#0b0c0c",
        HIT_HL=("#00703c", "white"), MAYBE_HL=("#ffdd00", "#0b0c0c"), SEARCH_C="#1d70b8", READ_C="#1d70b8", UNREAD_C="#d4351c",
        LEVELS={
            "problem": ("#d4351c", "#f4cdc6", "\u00d7", "Problem", "white"),
            "check": ("#f47738", "#fcd6c3", "\u26a0", "Check", "#0b0c0c"),
            "maybe": ("#ffdd00", "#fff7bf", "?", "Maybe", "#0b0c0c"),
            "ok": ("#00703c", "#cce2d8", "\u2713", "Good", "white"),
            "info": ("#1d70b8", "#d2e2f1", "\u25cf", "", "white"),
            "idle": ("#505a5f", "#e5e6e7", "\u25cf", "", "white"),
            "hit": ("#00703c", "#cce2d8", "\u2605", "Found", "white"),
        },
        BANNER={"problem": ("#d4351c", "white"), "check": ("#ffdd00", "#0b0c0c"), "info": ("#1d70b8", "white"),
                "ok": ("#00703c", "white"), "idle": ("#ffffff", "#0b0c0c"),
                "taking": ("#505a5f", "white")},
        KIND_C={"person": "#257de0", "place": "#00a383", "org": "#e8590c", "date": "#7b2d8b"},
        RADIUS=0,
    ),
}

NAME = "govuk"
# set by use(); listed here so editors and linters know the names
FONT = DARK = BG = PANEL = PANEL2 = BORDER = TEXT = MUTED = GOLD = GOLD_HI = GOLD_DK = INPUT_BG = VIEW_BG = None
HEADER_BG = HEADER_TEXT = HEADER_MUTED = HEADER_RULE = TAB_ON = PRIMARY = PRIMARY_HI = PRIMARY_SHADOW = ON_PRIMARY = None
BTN = BTN_HI = BTN_SHADOW = BTN_BORDER = CHECKED_BG = CHECKED_TEXT = TOAST_BG = TOAST_TEXT = TIP_BG = TIP_TEXT = None
HIT_HL = MAYBE_HL = SEARCH_C = READ_C = UNREAD_C = LEVELS = BANNER = RADIUS = DISABLED = KIND_C = None


def use(name):
    """Pick the look. Sets the module-level colour names and QSS."""
    global NAME, QSS
    NAME = name if name in THEMES else "govuk"
    globals().update(THEMES[NAME])
    QSS = _qss()


def apply_palette(app):
    from PySide6.QtGui import QColor, QPalette
    pal = app.palette()
    for role, col in ((QPalette.ColorRole.Window, BG), (QPalette.ColorRole.Base, INPUT_BG), (QPalette.ColorRole.Text, TEXT),
                      (QPalette.ColorRole.WindowText, TEXT), (QPalette.ColorRole.Button, BTN), (QPalette.ColorRole.ButtonText, TEXT),
                      (QPalette.ColorRole.Highlight, GOLD_DK if DARK else GOLD), (QPalette.ColorRole.HighlightedText, "#ffffff"),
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
    tick = TICK.as_posix()
    return (f"""
* {{ font-family: {FONT}; font-size: 11pt; color: {TEXT}; }}
QMainWindow, QDialog, QWidget#root {{ background: {BG}; }}
QToolTip {{ background: {TIP_BG}; color: {TIP_TEXT}; border: 2px solid {GOLD_DK if DARK else TEXT}; padding: 8px; font-size: 10.5pt; }}
QFrame#panel {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: {r + 2}px; }}
QLabel#panelTitle {{ font-size: 12pt; font-weight: 700; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#info {{ color: {MUTED}; font-size: 10pt; }}
QFrame#header {{ background: {HEADER_BG}; border: none; border-bottom: {1 if DARK else 6}px solid {HEADER_RULE}; }}
QFrame#header QLabel {{ color: {HEADER_TEXT}; }}
QFrame#header QLabel#muted {{ color: {HEADER_MUTED}; }}
QPushButton, QToolButton {{
    background: {BTN}; border: 1px solid {BTN_BORDER}; border-bottom: 3px solid {BTN_SHADOW}; border-radius: {r}px;
    padding: 6px 14px; min-height: 26px;
}}
QPushButton:hover, QToolButton:hover {{ background: {BTN_HI}; }}
QPushButton:pressed, QToolButton:pressed {{ border-bottom-width: 1px; padding-top: 8px; }}
QPushButton:disabled, QToolButton:disabled {{ color: {DISABLED}; background: {PANEL}; border: 1px dashed {DISABLED}; }}
QPushButton:checked, QToolButton:checked {{ background: {CHECKED_BG}; border-color: {GOLD}; border-bottom-color: {GOLD_HI if not DARK else GOLD_DK}; color: {CHECKED_TEXT}; }}
QPushButton:checked:disabled {{ background: {BTN_HI}; border-color: {MUTED}; border-bottom-color: {MUTED}; color: {TEXT}; }}
QPushButton:focus, QToolButton:focus {{ outline: none; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}
QPushButton#primary {{
    background: {PRIMARY}; color: {ON_PRIMARY}; border: none; border-bottom: 3px solid {PRIMARY_SHADOW}; border-radius: {r}px;
    font-size: 13pt; font-weight: 700; padding: 6px 20px; min-height: 34px;
}}
QPushButton#primary:hover {{ background: {PRIMARY_HI}; }}
QPushButton#primary:disabled {{ background: {BORDER}; color: {MUTED}; }}
QPushButton#danger {{ background: {LEVELS['problem'][0]}; color: white; border: none; border-bottom: 3px solid #55150b; font-weight: 700; }}
QPushButton#good {{ background: {'#1f6b46' if DARK else LEVELS['ok'][0]}; color: white; border: none; border-bottom: 3px solid #002d18; font-weight: 700; }}
QPushButton#good:hover {{ background: {'#26845a' if DARK else '#005a30'}; }}
QPushButton#good:disabled {{ background: {BORDER}; color: {MUTED}; border-bottom-color: {BORDER}; }}
QPushButton#tab {{ background: transparent; border: none; border-bottom: 4px solid transparent; border-radius: 0;
                   padding: 10px 12px 8px 12px; color: {HEADER_MUTED}; font-weight: 700; }}
QPushButton#tab:hover {{ color: {HEADER_TEXT}; }}
QPushButton#tab:checked {{ color: {TAB_ON}; border-bottom-color: {TAB_ON}; background: transparent; }}
QPushButton#chip {{ border-radius: {14 if DARK else 0}px; padding: 3px 10px; min-height: 20px; font-size: 10pt; font-weight: 700; border-bottom-width: 1px; }}
QPushButton#count {{ font-weight: 700; padding: 6px 8px; }}
QPushButton#link {{ background: transparent; border: none; color: {GOLD}; text-decoration: underline; padding: 0 4px; min-height: 0; }}
QPushButton#link:hover {{ color: {GOLD_HI}; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit {{
    background: {INPUT_BG}; border: {1 if DARK else 2}px solid {BORDER if DARK else TEXT}; border-radius: {r}px; padding: 5px;
    selection-background-color: {GOLD_DK if DARK else GOLD}; selection-color: white;
}}
QTextBrowser, QListView, QListWidget {{
    background: {INPUT_BG}; border: 1px solid {BORDER}; border-radius: {r}px; padding: 4px;
    selection-background-color: {GOLD_DK if DARK else GOLD}; selection-color: white;
}}
QComboBox#book {{ font-size: 12.5pt; font-weight: 700; min-width: 260px; padding: 5px 10px; }}
QComboBox#book QLineEdit {{ border: none; padding: 0; background: transparent; }}
QComboBox QAbstractItemView {{ background: {PANEL}; border: 1px solid {BORDER}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border: 3px solid {GOLD if DARK else '#ffdd00'}; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{ color: {DISABLED}; background: {PANEL}; border: 1px dashed {DISABLED}; }}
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
QCheckBox::indicator {{ width: 20px; height: 20px; border: 2px solid {MUTED if DARK else TEXT}; border-radius: {min(r, 5)}px; background: {INPUT_BG}; }}
QCheckBox::indicator:hover {{ border-color: {GOLD}; }}
QCheckBox::indicator:checked {{ background: {GOLD}; border-color: {GOLD}; image: url({tick}); }}
QProgressBar {{ background: {INPUT_BG}; border: none; border-radius: 3px; max-height: 6px; }}
QProgressBar::chunk {{ background: {GOLD}; border-radius: 3px; }}
""" + ("" if DARK else _qss_govuk()))


def _qss_govuk():
    """The light look, on top of the shared rules: as on a GOV.UK page, areas are set apart by space, a heading and a
    plain thin outline, and buttons are flat with only the shadow line under them."""
    return f"""
QFrame#panel {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 0; }}
QFrame#toolbar {{ background: {PANEL2}; border: none; }}
QLabel#panelTitle {{ font-size: 13pt; }}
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
QPushButton#count {{ border-bottom: 3px solid {BTN_SHADOW}; }}
QPushButton#count:disabled {{ border-bottom: 3px solid {BTN_HI}; }}
QPushButton#tab {{ border: none; border-bottom: 4px solid transparent; }}
QPushButton#tab:checked {{ border-bottom: 4px solid {TAB_ON}; }}
QPushButton#link {{ border: none; }}
QFrame#panel QTextBrowser, QFrame#panel QListWidget {{ border: 1px solid {BORDER}; }}
QTabWidget::pane {{ border: none; border-top: 1px solid {BORDER}; }}
QProgressBar, QProgressBar::chunk {{ border-radius: 0; }}
QFrame#toolbar QSpinBox:disabled {{ background: transparent; border: none; }}
"""


QSS = ""
use("govuk")
