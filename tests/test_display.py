import os
import shutil

import pytest

from chromint_llamaindex.config import Settings
from chromint_llamaindex.display import VirtualDisplay, chrome_env, default_mode


def test_mode_from_env(monkeypatch):
    monkeypatch.setenv("CHROMINT_DISPLAY", "headless")
    assert Settings().display == "headless"
    monkeypatch.setenv("CHROMINT_DISPLAY", "nonsense")
    assert Settings().display == default_mode()


def test_chrome_env_restores(monkeypatch):
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    with chrome_env(":7"):
        assert os.environ["DISPLAY"] == ":7" and "WAYLAND_DISPLAY" not in os.environ
    assert os.environ["DISPLAY"] == ":0" and os.environ["WAYLAND_DISPLAY"] == "wayland-0"


@pytest.mark.skipif(not shutil.which("Xvfb"), reason="no Xvfb")
def test_virtual_display_starts_and_stops():
    d = VirtualDisplay()
    try:
        assert d.name.startswith(":") and d.name != os.environ.get("DISPLAY")
        assert d._proc.poll() is None
    finally:
        d.close()
    assert d._proc.poll() is not None
