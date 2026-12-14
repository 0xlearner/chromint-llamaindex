"""Where the browser's window goes.

chromint's minter runs Chrome with a window (its native identity: a
headless Chrome is easier to tell apart). On a desktop that window opens
on the user's screen. `xvfb` gives Chrome a virtual screen of its own, so
it keeps the window and stays out of sight; `headless` drops the window.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from contextlib import contextmanager
from collections.abc import Iterator

MODES = ("xvfb", "headless", "screen")


def default_mode() -> str:
    if sys.platform.startswith("linux"):
        return "xvfb" if shutil.which("Xvfb") else "headless"
    return "headless"  # macOS, Windows: no Xvfb; a window would show


class VirtualDisplay:
    """An Xvfb server on a free display number, stopped with `close`."""

    def __init__(self, size: tuple[int, int] = (1920, 1080)) -> None:
        read, write = os.pipe()
        try:
            self._proc = subprocess.Popen(
                ["Xvfb", "-displayfd", str(write), "-screen", "0", f"{size[0]}x{size[1]}x24",
                 "-nolisten", "tcp"],
                pass_fds=(write,), stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        finally:
            os.close(write)
        # Xvfb writes the display number it took once it accepts clients.
        with os.fdopen(read) as f:
            number = f.readline().strip()
        if not number:
            self._proc.kill()
            raise RuntimeError("Xvfb did not start")
        self.name = f":{number}"

    def close(self) -> None:
        if self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()


@contextmanager
def chrome_env(display: str | None) -> Iterator[None]:
    """While Chrome starts: point it at `display` and away from Wayland (a
    Chrome that sees WAYLAND_DISPLAY may open there instead). Chrome keeps
    the environment it started with, so this only needs to span the launch."""
    if display is None:
        yield
        return
    saved = {k: os.environ.get(k) for k in ("DISPLAY", "WAYLAND_DISPLAY")}
    os.environ["DISPLAY"] = display
    os.environ.pop("WAYLAND_DISPLAY", None)
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


_CHROMES = ("google-chrome", "google-chrome-stable", "chrome", "chromium", "chromium-browser",
            "/opt/google/chrome/chrome",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
_PLATFORM = {
    "linux": "X11; Linux x86_64",
    "darwin": "Macintosh; Intel Mac OS X 10_15_7",
    "win32": "Windows NT 10.0; Win64; x64",
}


def headless_user_agent(chrome_path: str | None = None) -> str | None:
    """The User-Agent the installed Chrome sends with a window. Headless
    Chrome says "HeadlessChrome", which sites read as a bot and chromint's
    session export rejects (it disagrees with the computed identity); the
    minter takes no `user_agent`, so it goes in as a Chrome flag."""
    for candidate in ([chrome_path] if chrome_path else []) + list(_CHROMES):
        path = shutil.which(candidate) or (candidate if os.path.isfile(candidate) else None)
        if not path:
            continue
        try:
            out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.TimeoutExpired):
            continue
        version = next((w for w in out.split() if w[:1].isdigit() and "." in w), None)
        if version:
            platform = _PLATFORM.get(sys.platform, _PLATFORM["linux"])
            major = version.split(".")[0]
            return (f"Mozilla/5.0 ({platform}) AppleWebKit/537.36 (KHTML, like Gecko) "
                    f"Chrome/{major}.0.0.0 Safari/537.36")
    return None
