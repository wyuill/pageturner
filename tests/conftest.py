import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
EXAMPLES = ROOT / ".examples"


@pytest.fixture(autouse=True)
def _private_settings_files(tmp_path, monkeypatch):
    """Every test saves settings in its own temp folder: never the real capture_config.json or config.json."""
    import settings
    monkeypatch.setattr(settings, "CFG_PATH", tmp_path / "cfg.json")
    monkeypatch.setattr(settings, "SHARED_PATH", tmp_path / "shared_config.json")
    import secret
    monkeypatch.setattr(secret, "_path", lambda name: tmp_path / "keys" / f"{name}.key")


@pytest.fixture
def cfg(tmp_path):
    import settings
    c = dict(settings.DEFAULTS)
    c.update(base_dir=str(tmp_path / "out"), backup_dir="", poll_seconds=0.02,
             deep_read_dir=str(tmp_path / "engines"))          # not the readers and models installed on this computer
    return c
