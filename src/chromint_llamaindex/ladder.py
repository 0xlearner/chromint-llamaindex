"""The fetch ladder: HTTP first, a saved session's replay, a browser mint last.

Each URL climbs at most once per rung:

    saved session for the host? ── replay ── ok ───────────────► done
                                   walled: drop the session (it can be what's flagged)
    HTTP ── ok ────────────────────────────────────────────────► done
    judged in the way, and a browser could help ── mint (Chrome) ► done
                                                      (session saved for the host)

Rungs that end in a page a browser can't fix (login wall, 404) stop there.
Browser visits share one Chrome, `browser_tabs` tabs at a time, and one
site mints at most once at a time. Each site mints in its own browser
context, which keeps all of the site's cookies from one tab to the next
(the browser's own context loses session cookies once a site's tab
closes), and a session dropped as flagged takes its cookies out of the
browser too, so the next mint doesn't bring them back.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit, urlunsplit

from chromint import ChromintError, MintedSession
from chromint.http import Client
from chromint.browser import Page
from chromint.mint import MintContext, Minter, Replay

from .config import Settings
from .content import to_markdown
from .display import VirtualDisplay, chrome_env, headless_user_agent
from .judge import Judge, Observed, Verdict
from .pool import HostPool, retrying
from .rendermemory import NEEDS_BROWSER, RenderMemory, classify

log = logging.getLogger(__name__)


@dataclass
class Attempt:
    tier: str  # "http" | "replay" | "browser"
    seconds: float
    status: int | None = None
    verdict: Verdict | None = None
    error: str | None = None

    def label(self) -> str:
        if self.error:
            return f"{self.tier}:error"
        v = self.verdict
        p = f"({v.p_content:.2f})" if v and v.p_content is not None else ""
        return f"{self.tier}:{v.page_kind if v else '?'}{p}"


@dataclass
class Fetched:
    url: str
    final_url: str
    status: int | None
    html: str
    markdown: str
    content_type: str | None
    tier: str | None  # the rung that got the page; None when nothing did
    verdict: Verdict | None
    attempts: list[Attempt] = field(default_factory=list)
    #: How we know the page is complete: "checked" (HTTP and browser compared
    #: on this page), "remembered" (its template was checked before), or
    #: None (not checked; see `verdict.partial`).
    completeness: str | None = None

    @property
    def ok(self) -> bool:
        return self.verdict is not None and self.verdict.ok

    def trace(self) -> str:
        return " → ".join(a.label() for a in self.attempts)


def browser_proxy(proxy: str | None) -> dict[str, str]:
    """Chrome takes the proxy server and its credentials separately."""
    if not proxy:
        return {}
    parts = urlsplit(proxy)
    host = parts.hostname or ""
    netloc = f"{host}:{parts.port}" if parts.port else host
    options = {"proxy": urlunsplit((parts.scheme, netloc, "", "", ""))}
    if parts.username:
        options["proxy_username"] = unquote(parts.username)
        options["proxy_password"] = unquote(parts.password or "")
    return options


class FetchLadder:
    def __init__(
        self,
        settings: Settings | None = None,
        judge: Judge | None = None,
        pool: HostPool | None = None,
    ) -> None:
        self.settings = settings or Settings()
        self.judge = judge or Judge(self.settings)
        self.settings.sessions_dir.mkdir(parents=True, exist_ok=True)
        self._client: Client | None = None
        self._minter: Minter | None = None
        self._minter_lock = asyncio.Lock()
        self._display: VirtualDisplay | None = None
        #: One browser context per host, and contexts whose session was
        #: dropped, closed at the host's next visit (under its mint lock,
        #: so never under a tab still open).
        self._contexts: dict[str, MintContext] = {}
        self._retired: dict[str, list[MintContext]] = {}
        self._tabs = asyncio.Semaphore(self.settings.browser_tabs)
        self._replays: dict[str, Replay] = {}
        self._replay_locks: dict[str, asyncio.Lock] = {}
        self._mint_locks: dict[str, asyncio.Lock] = {}
        s = self.settings
        self.pool = pool or HostPool(s.max_concurrency, s.per_host, s.host_interval)
        #: Browser visits left (None: no cap). Callers with a budget set it.
        self.browser_budget: int | None = None
        #: Which templates need the browser, learned by comparing the views.
        self.memory = RenderMemory(self.settings.render_memory_dir)
        #: Visits of the budget that only `render` may use: a walled page
        #: escalating to the browser rarely pays off; a readable page
        #: whose price comes by JavaScript usually does.
        self.browser_reserve: int = 0

    async def __aenter__(self) -> FetchLadder:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        self._replays.clear()  # chromint clients close when collected
        self._client = None
        self._contexts.clear()  # closing the minter closes its contexts
        self._retired.clear()
        if self._minter is not None:
            await self._minter.close()
            self._minter = None
        if self._display is not None:
            self._display.close()
            self._display = None
        await self.judge.aclose()

    # ---- the ladder -------------------------------------------------------

    async def fetch(self, url: str, check: bool = False) -> Fetched:
        """`url` by the cheapest rung that reads it. With `check`, a page read
        over HTTP is also rendered and the two compared, whatever the render
        memory says (the caller suspects something is missing); the verdict
        is remembered for the page's template like any other check."""
        host = urlsplit(url).hostname or ""
        attempts: list[Attempt] = []
        last: Fetched | None = None
        replayed = False
        known = self.memory.get(url)
        if known is not None and known.verdict == NEEDS_BROWSER and known.agree >= 2 \
                and self.memory.rng.random() >= known.recheck():
            # Its template's content comes by JavaScript: HTTP would only be compared away.
            browsed = await self._browse(url, host, attempts, None, reserve=self.browser_reserve)
            if browsed.ok:
                browsed.completeness = "remembered"
                return browsed
        if self._fresh_session(host) is not None:
            replayed = True
            last = await self._via_replay(url, host, attempts)
            if last is not None and (last.ok or not last.verdict.escalate):
                return await self._fill(url, host, last, check)
            # Walled with the session: it may be the session itself that's
            # flagged, so drop it and try without one before a browser.
            self._drop_session(host)
        got = await self._via_http(url, host, attempts)
        if got is None and attempts[-1].error and "dns error" in attempts[-1].error:
            # The host doesn't resolve: a browser won't reach it either.
            return self._unreached(url, last, attempts)
        last = got or last
        if last is not None and (last.ok or not last.verdict.escalate):
            return await self._fill(url, host, last, check)
        # One mint per host at a time: URLs of a site that all need the
        # browser wait for the first mint, then replay its session.
        async with self._mint_locks.setdefault(host, asyncio.Lock()):
            if not replayed and self._fresh_session(host) is not None:
                got = await self._via_replay(url, host, attempts)
                if got is not None and (got.ok or not got.verdict.escalate):
                    return await self._fill(url, host, got, check)
        return await self._browse(url, host, attempts, last, reserve=self.browser_reserve)

    async def _fill(self, url: str, host: str, got: Fetched, force: bool = False) -> Fetched:
        """`got`, or the browser's version of the page when its template
        needs the browser. Pages are checked (both views compared, the
        answer remembered for the template) as `render_check` and the render
        memory say. Never worse than `got`: a failed visit keeps it."""
        mode = self.settings.render_check
        if not got.ok or (mode == "off" and not force):
            return got
        if not force and not self.memory.should_check(url, got.verdict.partial, mode):
            got.completeness = "remembered" if self.memory.get(url) is not None else None
            return got
        rendered = await self._browse(url, host, [], None, reserve=self.browser_reserve)
        if not rendered.ok:
            got.attempts.extend(rendered.attempts)
            return got
        verdict = classify(got.markdown, rendered.markdown)
        if verdict is not None:
            self.memory.record(url, verdict)
        richer = len(rendered.markdown.split()) >= 1.2 * len(got.markdown.split())
        if verdict == NEEDS_BROWSER or (verdict is None and richer):
            rendered.attempts = got.attempts + rendered.attempts
            rendered.completeness = "checked"
            return rendered
        got.attempts.extend(rendered.attempts)
        got.completeness = "checked"
        return got

    async def render(self, url: str, until: re.Pattern[str] | None = None, wait: float = 10.0) -> Fetched:
        """Load `url` in the browser even though plain HTTP read it: for
        pages whose data (a price) is filled in by JavaScript. With `until`,
        scroll once and wait up to `wait` seconds for the page's visible
        text to match it (prices that load after the page goes quiet).
        Counts against `browser_budget` like any browser visit."""
        return await self._browse(url, urlsplit(url).hostname or "", [], None, until, wait)

    async def _browse(self, url: str, host: str, attempts: list[Attempt], last: Fetched | None,
                      until: re.Pattern[str] | None = None, wait: float = 0.0, reserve: int = 0) -> Fetched:
        async with self._mint_locks.setdefault(host, asyncio.Lock()):
            if self.browser_budget is not None:
                if self.browser_budget <= reserve:  # the caller's cap on Chrome launches
                    attempts.append(Attempt("browser", 0.0, None, None, error="browser budget used up"))
                    return self._unreached(url, last, attempts)
                self.browser_budget -= 1
            async with self._tabs, self.pool.slot(host):
                browsed = await self._via_browser(url, host, attempts, until, wait)
        if browsed is not None:
            return browsed
        return self._unreached(url, last, attempts)

    def _unreached(self, url: str, last: Fetched | None, attempts: list[Attempt]) -> Fetched:
        return Fetched(
            url=url,
            final_url=last.final_url if last else url,
            status=last.status if last else None,
            html=last.html if last else "",
            markdown=last.markdown if last else "",
            content_type=last.content_type if last else None,
            tier=None,
            verdict=last.verdict if last else None,
            attempts=attempts,
        )

    async def _via_http(self, url: str, host: str, attempts: list[Attempt]) -> Fetched | None:
        start = time.monotonic()
        try:
            client = self.http_client()

            async def get() -> Any:
                async with self.pool.slot(host):
                    return await client.get(url)

            r = await retrying(get)
            self._note_status(host, r.status)
        except ChromintError as exc:
            attempts.append(Attempt("http", time.monotonic() - start, error=_error(exc)))
            return None
        return await self._judged("http", url, r.status, r.url, r.text(), r.header("content-type"), start, attempts)

    async def _via_replay(self, url: str, host: str, attempts: list[Attempt]) -> Fetched | None:
        start = time.monotonic()
        try:
            # A Replay sends one request at a time.
            async with self._replay_locks.setdefault(host, asyncio.Lock()), self.pool.slot(host):
                r = await self._replay(host).get(url)
            self._note_status(host, r.status)
        except (ChromintError, ValueError, OSError) as exc:
            attempts.append(Attempt("replay", time.monotonic() - start, error=_error(exc)))
            return None
        return await self._judged("replay", url, r.status, r.url, r.text(), r.header("content-type"), start, attempts)

    async def _via_browser(self, url: str, host: str, attempts: list[Attempt],
                           until: re.Pattern[str] | None = None, wait: float = 0.0) -> Fetched | None:
        start = time.monotonic()
        try:
            context = await self._context(host)
            # A first visit from a fresh IP often lands on a challenge whose
            # scripts set the cookies that let the next visit through. A reload
            # of the same tab doesn't; a new tab in the same context does.
            for visit in range(2):
                run = await context.open(url)
                page = run.page
                await _settle(page, timeout_ms=6_000)
                await _pass_guest_gate(page, url)
                if until is not None:
                    await _await_text(page, until, wait)
                else:
                    await _await_still(page)
                html = await page.content()
                final_url = await page.url()
                # The browser shows no status; a rendered page counts as 200.
                fetched = await self._judged(
                    "browser", url, 200, final_url, html, "text/html", start, attempts
                )
                if fetched.verdict.page_kind == "captcha_or_challenge":
                    # Checks like Cloudflare's often pass by themselves and
                    # then redirect: give the page time to change.
                    changed = await _await_change(page, html)
                    if changed is not None:
                        html, final_url = changed
                        fetched = await self._judged(
                            "browser", url, 200, final_url, html, "text/html", start, attempts
                        )
                if visit or fetched.ok or fetched.verdict.page_kind != "captcha_or_challenge":
                    break
                await run.finish(host)  # close the challenged tab; try a new one
            session = await run.finish(host)
        except ChromintError as exc:
            attempts.append(Attempt("browser", time.monotonic() - start, error=_error(exc)))
            return None
        if fetched.ok:
            self._save_session(host, session)
        return fetched

    async def _judged(
        self,
        tier: str,
        url: str,
        status: int,
        final_url: str,
        text: str,
        content_type: str | None,
        start: float,
        attempts: list[Attempt],
    ) -> Fetched:
        markdown = await asyncio.to_thread(to_markdown, text, content_type, final_url)
        verdict = await self.judge.assess(Observed(status, final_url, text, markdown, content_type, requested=url))
        attempts.append(Attempt(tier, time.monotonic() - start, status, verdict))
        return Fetched(
            url=url,
            final_url=final_url,
            status=status,
            html=text,
            markdown=markdown,
            content_type=content_type,
            tier=tier if verdict.ok else None,
            verdict=verdict,
            attempts=attempts,
        )

    # ---- resources --------------------------------------------------------

    def _note_status(self, host: str, status: int) -> None:
        if status in (429, 503):
            self.pool.backoff(host, self.settings.host_backoff)

    def http_client(self) -> Client:
        """The shared HTTP client (also for requests outside the ladder,
        such as robots.txt)."""
        if self._client is None:
            s = self.settings
            self._client = Client(
                chrome=s.chrome, os=s.os, proxy=s.proxy, timeout=s.timeout,
                public_only=True, max_body=s.max_body,
            )
        return self._client

    async def _get_minter(self) -> Minter:
        async with self._minter_lock:
            if self._minter is None:
                mode = self.settings.display
                options: dict[str, Any] = {}
                if mode == "headless":
                    options["headless"] = True
                    ua = await asyncio.to_thread(headless_user_agent)
                    if ua:
                        options["extra_args"] = [f"--user-agent={ua}"]
                if mode == "xvfb" and self._display is None:
                    self._display = await asyncio.to_thread(VirtualDisplay)
                with chrome_env(self._display.name if self._display else None):
                    self._minter = await Minter.launch(
                        vendors=[], settle=3.0, persona_dir=str(self.settings.persona_dir),
                        **options,
                        **browser_proxy(self.settings.browser_proxy),
                    )
            return self._minter

    async def _context(self, host: str) -> MintContext:
        """The host's browser context (the caller holds its mint lock)."""
        for retired in self._retired.pop(host, []):
            await retired.close()
        if host not in self._contexts:
            minter = await self._get_minter()
            # The browser's proxy; the host's own persona, kept across restarts.
            self._contexts[host] = await minter.new_context(site=host)
        return self._contexts[host]

    def _replay(self, host: str) -> Replay:
        if host not in self._replays:
            session = MintedSession.load(self._session_path(host))
            s = self.settings
            self._replays[host] = Replay(
                session, proxy=s.proxy, timeout=s.timeout, public_only=True, max_body=s.max_body
            )
        return self._replays[host]

    # ---- sessions on disk -------------------------------------------------

    def _session_path(self, host: str) -> Path:
        return self.settings.sessions_dir / f"{host}.json"

    def _fresh_session(self, host: str) -> Path | None:
        path = self._session_path(host)
        if not path.exists():
            return None
        if time.time() - path.stat().st_mtime > self.settings.session_max_age:
            self._drop_session(host)
            return None
        return path

    def _save_session(self, host: str, session: MintedSession) -> None:
        path = self._session_path(host)
        session.save(path)
        path.chmod(0o600)  # cookies are bearer credentials
        self._replays.pop(host, None)

    def _drop_session(self, host: str) -> None:
        self._replays.pop(host, None)
        self._session_path(host).unlink(missing_ok=True)
        # The browser still holds the cookies the session was made of: the
        # next mint starts from a fresh context.
        if (context := self._contexts.pop(host, None)) is not None:
            self._retired.setdefault(host, []).append(context)


async def _settle(page: Page, timeout_ms: int = 15_000) -> None:
    """Wait for the page's network to go quiet for a second; a page that
    never does is still a page."""
    try:
        await page.wait_for_network_idle(idle_ms=1_000, timeout_ms=timeout_ms)
    except ChromintError:
        pass


#: A store's "sign in or browse as a guest" choice: the guest option is
#: what a visitor without an account clicks. Not a sign-in, not a captcha.
GUEST = re.compile(r"\b(?:browse|continue|shop|proceed) as (?:a )?guest\b", re.I)


async def _pass_guest_gate(page: Page, url: str) -> bool:
    """Click "Browse as a guest" if the page asks, then come back to `url`
    if the site left us on its landing page."""
    try:
        m = GUEST.search(await page.text())
        if m is None:
            return False
        await page.click_by_text(m.group(0))
        await _settle(page, timeout_ms=10_000)
        if urlsplit(await page.url()).path != urlsplit(url).path:
            await page.goto(url)
            await _settle(page)
        return True
    except ChromintError:
        return False


async def _await_text(page: Page, pattern: re.Pattern[str], timeout: float) -> bool:
    """Scroll through the page once (deferred parts load when seen), then
    wait up to `timeout` seconds for its visible text to match `pattern`."""
    deadline = time.monotonic() + timeout
    try:
        await page.evaluate("window.scrollTo(0, document.body.scrollHeight / 3)")
    except ChromintError:
        pass
    while True:
        try:
            if pattern.search(await page.text()):
                return True
        except ChromintError:
            pass
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(1.0)


async def _await_still(page: Page, still: float = 2.0, cap: float = 10.0) -> None:
    """Scroll once (deferred parts load when seen), then wait until the
    visible text stops growing for `still` seconds, at most `cap`. Network
    quiet alone isn't the signal: a third of pages never go quiet (ads,
    live data), and app pages fill in after it (eval/waits.py)."""
    try:
        await page.evaluate("window.scrollTo(0, document.body.scrollHeight / 3)")
    except ChromintError:
        pass
    start = last_growth = time.monotonic()
    best = 0
    while time.monotonic() - start < cap:
        await asyncio.sleep(0.5)
        try:
            n = len((await page.text()).split())
        except ChromintError:
            continue  # mid-navigation
        if n > best * 1.02 + 5:
            best, last_growth = n, time.monotonic()
        if time.monotonic() - last_growth >= still and best >= 30:
            return


async def _await_change(page: Page, html: str, timeout: float = 15.0) -> tuple[str, str] | None:
    """The page's (html, url) once it's no longer `html` and has settled, or
    None if it didn't change within `timeout` seconds."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        await asyncio.sleep(1.5)
        try:
            current = await page.content()
        except ChromintError:
            continue  # mid-navigation
        if current != html:
            await _settle(page, timeout_ms=8_000)
            try:
                return await page.content(), await page.url()
            except ChromintError:
                return current, await page.url()
    return None


def _error(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {str(exc)[:200]}"
