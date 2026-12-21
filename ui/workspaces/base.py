"""A workspace is one top-level tab (Capture, Review, Search, ... future analysis tools).

To add a new tool: subclass Workspace, set `title` and `tooltip`, build widgets in __init__ using
`self.ctl` (shared state + signals: book_changed, selected, page_updated, pages_reset ...) and add the
class to WORKSPACES in ui/workspaces/__init__.py."""
from PySide6.QtWidgets import QWidget


class Workspace(QWidget):
    title = "Workspace"
    tooltip = ""

    def __init__(self, ctl, main):
        super().__init__()
        self.ctl, self.main = ctl, main

    def activated(self):
        """Called when the tab is shown."""

    def deactivated(self):
        """Called when another tab is shown."""
