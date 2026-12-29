"""Scrolling with a finger: swipe anywhere on a list, a page of text, the settings or the help. Qt leaves that out, so on a touch
screen only the thin scroll bar worked. A mouse wheel and a touchpad work without this.

Qt also makes mouse presses out of touches. Those of a swipe are kept from what is under the finger, or it would be clicked."""
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractScrollArea, QGraphicsView, QScroller, QScrollerProperties,
                               QWidget)

State = QScroller.State


class TouchScroll(QObject):
    def __init__(self, app):
        super().__init__(app)
        self.swiping = False             # this touch scrolls (or stops what is still rolling): it is not a tap
        app.installEventFilter(self)
        # This starts once the window is built (see app.py), so what has been styled by then is added now: no more Polish comes for it.
        for w in app.allWidgets():
            if isinstance(w, QAbstractScrollArea) and w.testAttribute(Qt.WidgetAttribute.WA_WState_Polished):
                self.add(w)

    def eventFilter(self, obj, e):
        t = e.type()
        if t == QEvent.Type.Polish and isinstance(obj, QAbstractScrollArea):       # about to be shown for the first time
            self.add(obj)
        elif t == QEvent.Type.TouchBegin and not isinstance(obj, QWidget):          # the window gets it first: a new touch
            self.swiping = False
        elif self.swiping and isinstance(obj, QWidget) and t in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease) \
                and e.source() != Qt.MouseEventSource.MouseEventNotSynthesized:
            if t == QEvent.Type.MouseButtonRelease:
                self.swiping = False
                if isinstance(obj, QAbstractButton):
                    obj.setDown(False)
            return True
        return False

    def add(self, area):
        """Pictures are dragged about in their own way, and so is the strip of pages (see Filmstrip): not those."""
        if isinstance(area, QGraphicsView) or getattr(area, "own_drag", False) or area.property("swipes"):
            return
        area.setProperty("swipes", True)
        if isinstance(area, QAbstractItemView):
            area.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)       # not a whole row at a time
        QScroller.grabGesture(area.viewport(), QScroller.ScrollerGestureType.TouchGesture)
        scroller = QScroller.scroller(area.viewport())
        props = scroller.scrollerProperties()
        for way in (QScrollerProperties.ScrollMetric.VerticalOvershootPolicy, QScrollerProperties.ScrollMetric.HorizontalOvershootPolicy):
            props.setScrollMetric(way, QScrollerProperties.OvershootPolicy.OvershootAlwaysOff)
        scroller.setScrollerProperties(props)
        before = [State.Inactive]

        def changed(now):
            if now == State.Pressed:
                self.swiping = before[0] == State.Scrolling
            elif now == State.Dragging:
                self.swiping = True
            before[0] = now
        scroller.stateChanged.connect(changed)
