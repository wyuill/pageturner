"""A workspace is one top-level tab (Capture, Review, Search, ... future analysis tools).

To add a new tool: subclass Workspace, set `title` (its name in the code), `label` (what its tab says) and `tooltip`, build widgets in __init__ using
`self.ctl` (shared state + signals: book_changed, selected, page_updated, pages_reset ...) and add the
class to WORKSPACES in ui/workspaces/__init__.py."""
from PySide6.QtWidgets import QWidget


class Workspace(QWidget):
    title = label = "Workspace"
    tooltip = ""

    def __init__(self, ctl, main):
        super().__init__()
        self.ctl, self.main = ctl, main

    def showing(self):
        """Whether this is the tab in front. The others leave their work until they are shown (see activated)."""
        there, i = self.main.workspaces, getattr(self.main, "current", 0)
        return not there or i < len(there) and there[i] is self

    def activated(self):
        """Called when the tab is shown."""

    def deactivated(self):
        """Called when another tab is shown."""
