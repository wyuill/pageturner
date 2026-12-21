import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
EXAMPLES = ROOT / ".examples"


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    import settings
    monkeypatch.setattr(settings, "CFG_PATH", tmp_path / "cfg.json")
    c = dict(settings.DEFAULTS)
    c.update(base_dir=str(tmp_path / "out"), backup_dir="", poll_seconds=0.02)
    return c
