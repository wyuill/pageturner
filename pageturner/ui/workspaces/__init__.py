"""Top-level tabs. Add future analysis tools here (see base.Workspace), or as a tab inside Analysis."""
from pageturner.ui.workspaces.analysis import AnalysisWorkspace
from pageturner.ui.workspaces.capture import CaptureWorkspace
from pageturner.ui.workspaces.home import HomeWorkspace
from pageturner.ui.workspaces.review import ReviewWorkspace

WORKSPACES = [CaptureWorkspace, ReviewWorkspace, AnalysisWorkspace, HomeWorkspace]      # Home is the first tab, but the last here: see home.HOME
