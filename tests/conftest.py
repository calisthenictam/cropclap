import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import pytest


@pytest.fixture(scope="session")
def qt():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    yield app


@pytest.fixture
def settings(tmp_path):
    from cropclap.config import Settings
    s = Settings(tmp_path / "settings.json")
    s["folder"] = str(tmp_path / "shots")
    return s
