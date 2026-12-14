"""Settings, from the environment (and `.env`)."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name, "").strip()
    return value or default


@dataclass
class Settings:
    #: codiv.ai key for the decision model; without one the judge uses heuristics only.
    codiv_api_key: str | None = field(default_factory=lambda: _env("CODIV_API_KEY"))
    codiv_url: str = field(
        default_factory=lambda: _env("CODIV_URL", "https://api.codiv.ai/v1/systemone")
    )
    decider_model: str = "openjev-latest"
    decider_timeout: float = 20.0
    #: "auto": heuristics, the decider for what they can't settle;
    #: "decider": the decider for every response; "heuristic": never the decider.
    judge_mode: str = field(default_factory=lambda: _env("JUDGE_MODE", "auto"))
    #: Below this P(real content) the response is in the way.
    threshold: float = 0.5
    #: When a page HTTP read is also loaded in the browser to check it's
    #: complete (rendermemory.py): "off" never; "suspect" for a page of a
    #: template never checked whose HTML looks partly rendered; "host" also
    #: for a new template on a host with no checks yet or with a template
    #: that needed the browser; "new" for the first page of every template.
    #: In all but "off", templates known to need the
    #: browser go there, and known-good ones are re-checked on a sample.
    render_check: str = field(default_factory=lambda: _render_check())
    #: Where Chrome's window goes: "xvfb" (a virtual screen; the default
    #: on Linux with Xvfb installed), "headless" (no window), "screen" (the
    #: user's display). Env CHROMINT_DISPLAY.
    display: str = field(default_factory=lambda: _display())
    render_memory_dir: Path = field(
        default_factory=lambda: Path(_env("RENDER_MEMORY_DIR", ".render-memory"))
    )
    #: `scheme://user:pass@host:port`, for the HTTP client, replays and mints.
    #: Opt in with CHROMINT_USE_PROXY=1 (it's metered; dev runs go direct).
    proxy: str | None = field(default_factory=lambda: _proxy("CHROMINT_PROXY"))
    #: Chrome's proxy, when it can't use `proxy`: Chrome has no SOCKS5 login and
    #: no `socks5h://`, so give it the provider's HTTP endpoint (same sticky session).
    browser_proxy: str | None = field(
        default_factory=lambda: _proxy("CHROMINT_BROWSER_PROXY") or _proxy("CHROMINT_PROXY")
    )
    chrome: str = "latest"
    #: The identity's OS. The host's by default: sites compare the claimed OS
    #: with the TCP/IP stack's (Amazon walls a Windows identity sent from Linux).
    os: str = field(default_factory=lambda: _env("CHROMINT_OS", _host_os()))
    timeout: float = 30.0
    max_body: int = 8 << 20
    #: Requests in flight at once, overall and per host.
    max_concurrency: int = 8
    per_host: int = 2
    #: Browser tabs open at once in the shared Chrome (each a different site).
    browser_tabs: int = 3
    #: Seconds between request starts on one host (jittered ×0.5–1.5).
    host_interval: float = 0.5
    #: Seconds a host waits after a 429/503 (jittered).
    host_backoff: float = 10.0
    #: A saved session older than this (s) is minted again.
    session_max_age: float = 30 * 60
    sessions_dir: Path = field(default_factory=lambda: Path(_env("SESSIONS_DIR", ".sessions")))
    #: Each host's GPU persona (WebGL vendor/renderer, canvas/audio noise
    #: seed), so a host that sees the same cookies after a restart also sees
    #: the same graphics hardware. Env PERSONA_DIR.
    persona_dir: Path = field(default_factory=lambda: Path(_env("PERSONA_DIR", ".personas")))


def _render_check() -> str:
    value = (_env("CHROMINT_RENDER_CHECK", "") or "").lower()
    if value in ("off", "suspect", "host", "new"):
        return value
    return "suspect"


def _display() -> str:
    from .display import MODES, default_mode

    value = (_env("CHROMINT_DISPLAY", "") or "").lower()
    return value if value in MODES else default_mode()


def _host_os() -> str:
    if sys.platform.startswith("win"):
        return "windows"
    return "macos" if sys.platform == "darwin" else "linux"


def _proxy(name: str) -> str | None:
    if (_env("CHROMINT_USE_PROXY", "") or "").lower() not in ("1", "true", "yes"):
        return None
    return _env(name)
