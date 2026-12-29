"""Top-level tabs. Add future analysis tools here (see base.Workspace), or as a tab inside Analysis."""
from pageturner.ui.workspaces.analysis import AnalysisWorkspace
from pageturner.ui.workspaces.capture import CaptureWorkspace
from pageturner.ui.workspaces.review import ReviewWorkspace

WORKSPACES = [CaptureWorkspace, ReviewWorkspace, AnalysisWorkspace]
