import importlib.util
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest


@pytest.fixture
def controller(monkeypatch):
    for name in (
        "channels",
        "midi",
        "mixer",
        "plugins",
        "transport",
        "patterns",
        "playlist",
        "general",
    ):
        monkeypatch.setitem(sys.modules, name, Mock())
    path = Path(__file__).parents[1] / "fl_controller/device_FLStudioMCP.py"
    spec = importlib.util.spec_from_file_location("controller", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module
