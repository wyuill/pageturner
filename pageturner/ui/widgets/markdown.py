"""Showing what you type as Markdown (see mdtext.py): a box that is formatted until you click it to edit, and lists and tables whose cells
are formatted."""
import re

from PySide6.QtCore import QEvent, QSize, Qt, QUrl
from PySide6.QtGui import QAbstractTextDocumentLayout, QDesktopServices, QPalette, QTextCharFormat, QTextCursor, QTextDocument, QTextFormat
from PySide6.QtWidgets import QApplication, QHBoxLayout, QPlainTextEdit, QStackedWidget, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTextBrowser, QWidget

from pageturner import mdtext
from pageturner.ui.widgets.common import Corner, icon_button

FEATURES = QTextDocument.MarkdownFeature.MarkdownDialectGitHub | QTextDocument.MarkdownFeature.MarkdownNoHTML
HINT = "Click to edit. You can use Markdown: # heading, **bold**, *italic*, - list, | tables |, [words](https://\u2026)"
KEYS = {Qt.Key.Key_B: "bold", Qt.Key.Key_I: "italic", Qt.Key.Key_K: "link"}
BUTTONS = (("bold", "Bold (Ctrl+B)"), ("italic", "Italic (Ctrl+I)"), ("link", "Link to a web address (Ctrl+K)"), ("heading", "Heading"), ("list", "List"),
           ("numbers", "Numbered list"), ("table", "Table"))


def set_markdown(doc, text, only_words=False):
    """Put text in a document, formatted. only_words: bold, italics and links, but no lists or headings (for a cell)."""
    doc.setMarkdown(mdtext.inline(text) if only_words else mdtext.prepare(text), FEATURES)
    block = doc.begin()
    while block.isValid():
        level = block.blockFormat().headingLevel()
        if level:                                        # Qt makes them twice the size, too big for a box of a few lines
            cur, fmt = QTextCursor(block), QTextCharFormat()
            fmt.setProperty(QTextFormat.Property.FontSizeAdjustment, 1 if level == 1 else 0)
            cur.select(QTextCursor.SelectionType.BlockUnderCursor)
            cur.mergeCharFormat(fmt)
        block = block.next()


def same_place(shown, at, typed):
    """Where in the text as typed the place `at` of the formatted text is: the same letters come next. They come in the same order in both, but
    for the marks of Markdown, the numbers of lists and the addresses of links."""
    a, b = ([i for i, c in enumerate(t) if c.isalnum()] for t in (shown, typed))
    k = sum(i < at for i in a)
    if k >= len(a) or not b:
        return len(typed)
    nexts, every = "".join(shown[i] for i in a[k:k + 24]), "".join(typed[i] for i in b)
    for n in (24, 8):
        found = [m.start() for m in re.finditer(f"(?={re.escape(nexts[:n])})", every)]
        if found:
            i = b[min(found, key=lambda f: abs(f / len(b) - k / len(a)))]
            return min(i + 1 if at > a[k] else i, len(typed))
    return b[min(len(b) - 1, k * len(b) // len(a))]


class _View(QTextBrowser):
    def loadResource(self, _kind, _url):
        """Nothing is fetched because of what a note says."""


class MarkdownBox(QStackedWidget):
    """What you typed, formatted; click it (or Tab to it) to edit it as plain text in .edit, and leave it to see it formatted again."""

    def __init__(self, placeholder="", parent=None, only_words=False):
        """only_words: see set_markdown."""
        super().__init__(parent)
        self.only_words = only_words
        self.view, self.edit = _View(), QPlainTextEdit()
        self.editing, self._pressed, self._stale = False, None, True
        self.view.setOpenLinks(False)
        self.view.anchorClicked.connect(self._link)
        self.view.setToolTip(HINT)
        self.edit.setPlaceholderText(placeholder)
        self.edit.setTabChangesFocus(True)
        self.view.setTabChangesFocus(True)
        for w in (self.edit, self.view):
            self.addWidget(w)
            w.installEventFilter(self)
        self.view.viewport().installEventFilter(self)
        self.edit.textChanged.connect(self._changed)

    def _changed(self):
        self._stale = True
        if not self.editing:
            self.show_formatted()

    def show_formatted(self):
        """The formatted text, or the box to type in if there is none."""
        text, at = self.edit.toPlainText(), self.view.verticalScrollBar().value() if self.editing else 0       # another note: from its top
        self.editing = False
        if text.strip() and self._stale:
            set_markdown(self.view.document(), text, self.only_words)
            self.view.moveCursor(QTextCursor.MoveOperation.Start)
            self.view.verticalScrollBar().setValue(at)
            self._stale = False
        self.setCurrentWidget(self.view if text.strip() else self.edit)

    def start(self, clicked=None):
        """Edit the text. clicked: where in the formatted text, to put the cursor there as nearly as can be told."""
        self.editing = True
        self.setCurrentWidget(self.edit)
        self.edit.setFocus()
        if clicked is not None:
            cur = self.edit.textCursor()
            cur.setPosition(same_place(self.view.toPlainText(), clicked.position(), self.edit.toPlainText()))
            self.edit.setTextCursor(cur)
            self.edit.ensureCursorVisible()

    def bar(self):
        """The buttons to put above the box. They come when the one in its corner is pressed."""
        w = QWidget()
        row = QHBoxLayout(w)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        for what, tip in BUTTONS[:3] if self.only_words else BUTTONS:
            b = icon_button(what, tip, lambda _c=False, what=what: self.put(what))
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)             # the box stays the one being typed in
            row.addWidget(b)
        row.addStretch()
        close = icon_button("cancel", "Put these buttons away", w.hide)
        close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        row.addWidget(close)
        self.corner = Corner("text", "Bold, headings, lists and so on" if not self.only_words else "Bold, italic and links", w, self.edit, self.view)
        return w

    def put(self, what):
        """What a button does (see mdtext.mark), to what is selected or where the cursor is."""
        if self.currentWidget() is self.view:
            chosen = self.view.textCursor()
            text, shown = self.edit.toPlainText(), self.view.toPlainText()
            a, b = (same_place(shown, x, text) for x in (chosen.selectionStart(), chosen.selectionEnd())) if chosen.hasSelection() else (len(text), len(text))
            self.start()
            self._choose(a, b)
        elif not self.editing:
            self.start()
        cur, text = self.edit.textCursor(), self.edit.toPlainText()
        new, a, b = mdtext.mark(text, cur.selectionStart(), cur.selectionEnd(), what)
        i, j = 0, 0                                      # only what is different is replaced, as one step to undo
        while i < min(len(text), len(new)) and text[i] == new[i]:
            i += 1
        while j < min(len(text), len(new)) - i and text[-1 - j] == new[-1 - j]:
            j += 1
        cur.setPosition(i)
        cur.setPosition(len(text) - j, QTextCursor.MoveMode.KeepAnchor)
        cur.insertText(new[i:len(new) - j])
        self._choose(a, b)

    def _choose(self, a, b):
        cur = self.edit.textCursor()
        cur.setPosition(a)
        cur.setPosition(b, QTextCursor.MoveMode.KeepAnchor)
        self.edit.setTextCursor(cur)
        self.edit.ensureCursorVisible()

    def _key(self, e):
        """Ctrl+B and so on, and a list that goes on with Enter. True if that was it."""
        if e.modifiers() == Qt.KeyboardModifier.ControlModifier and e.key() in KEYS:
            if e.type() == QEvent.Type.ShortcutOverride:
                e.accept()
            else:
                self.put(KEYS[e.key()])
            return True
        cur = self.edit.textCursor()
        if self.only_words or e.type() != QEvent.Type.KeyPress or e.key() != Qt.Key.Key_Return or e.modifiers() or cur.hasSelection():
            return False
        sign = mdtext.next_item(self.edit.toPlainText()[:cur.position()])
        if sign is None:
            return False
        if sign:
            cur.insertText("\n" + sign)
        else:                                            # Enter twice ends it
            cur.movePosition(QTextCursor.MoveOperation.StartOfBlock, QTextCursor.MoveMode.KeepAnchor)
            cur.removeSelectedText()
        self.edit.setTextCursor(cur)
        self.edit.ensureCursorVisible()
        return True

    def eventFilter(self, obj, e):
        t = e.type()
        if obj is self.edit and t in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride):
            return self._key(e)
        if obj is self.edit:
            if t == QEvent.Type.FocusIn:
                self.editing = True
            elif t == QEvent.Type.FocusOut and e.reason() not in (Qt.FocusReason.PopupFocusReason, Qt.FocusReason.ActiveWindowFocusReason):
                self.show_formatted()                    # not for the right-click menu, nor to copy something from another program
        elif obj is self.view:
            if t == QEvent.Type.FocusIn and e.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason):
                self.start()
        elif t == QEvent.Type.MouseButtonPress and e.button() == Qt.MouseButton.LeftButton:
            self._pressed = e.position().toPoint()
        elif t == QEvent.Type.MouseButtonRelease and self._pressed is not None:
            at, near = e.position().toPoint(), QApplication.startDragDistance()
            still, self._pressed = (at - self._pressed).manhattanLength() < near, None
            if still and not self.view.anchorAt(at) and not self.view.textCursor().hasSelection():
                self.start(self.view.cursorForPosition(at))
                return True
        return False

    @staticmethod
    def _link(url):
        if url.scheme().lower() in ("http", "https", "mailto"):
            QDesktopServices.openUrl(QUrl(url))


class MarkdownCells(QStyledItemDelegate):
    """Draws the items of a list, or the cells of a table, formatted, each as high as it needs. before(row) gives what goes in front, such as a
    pin's number, which is not part of what is edited."""
    PAD = 4

    def __init__(self, view, before=lambda row: ""):
        super().__init__(view)
        self.view, self.before, self._docs = view, before, {}

    def _doc(self, text, width, font):
        key = text, width, font.key()
        doc = self._docs.get(key)
        if doc is None:
            if len(self._docs) > 1000:
                self._docs.clear()
            doc = self._docs[key] = QTextDocument()
            doc.setDefaultFont(font)
            doc.setDocumentMargin(0)
            set_markdown(doc, text, only_words=True)
            doc.setTextWidth(max(20, width))
        return doc

    def _parts(self, option, index, width):
        before = self.before(index.row())
        lead = option.fontMetrics.horizontalAdvance(before) if before else 0
        return before, lead, self._doc(str(index.data() or ""), width - lead - 2 * self.PAD, option.font)

    def sizeHint(self, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        width = self.view.columnWidth(index.column()) if hasattr(self.view, "columnWidth") else self.view.viewport().width()
        doc = self._parts(opt, index, width)[2]
        return QSize(60, max(int(doc.size().height()), opt.fontMetrics.height()) + 2 * self.PAD)

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        before, lead, doc = self._parts(opt, index, opt.rect.width())
        opt.text = ""
        (opt.widget.style() if opt.widget else QApplication.style()).drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        ctx = QAbstractTextDocumentLayout.PaintContext()
        ink = opt.palette.color(QPalette.ColorRole.HighlightedText if opt.state & QStyle.StateFlag.State_Selected else QPalette.ColorRole.Text)
        ctx.palette.setColor(QPalette.ColorRole.Text, ink)
        painter.save()
        painter.setClipRect(opt.rect)
        painter.translate(opt.rect.left() + self.PAD, opt.rect.top() + self.PAD)
        if before:
            painter.setPen(ink)
            painter.setFont(opt.font)
            painter.drawText(0, opt.fontMetrics.ascent(), before)
        painter.translate(lead, 0)
        doc.documentLayout().draw(painter, ctx)
        painter.restore()
