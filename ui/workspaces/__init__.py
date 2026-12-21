"""Top-level tabs. Add future analysis tools here (see base.Workspace), or as a tab inside Analysis."""
from ui.workspaces.analysis import AnalysisWorkspace
from ui.workspaces.capture import CaptureWorkspace
from ui.workspaces.review import ReviewWorkspace

WORKSPACES = [CaptureWorkspace, ReviewWorkspace, AnalysisWorkspace]
