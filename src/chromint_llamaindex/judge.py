"""Is this response the page, or something in the way?

Cheap heuristics settle the clear cases; a System One decision model
(pplx-decider on codiv.ai) answers the rest with calibrated probabilities.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote, urlsplit

import httpx

from .config import Settings
from .parsing import html_tree

log = logging.getLogger(__name__)

PAGE_KINDS = {
    "content": "the real page content a visitor asked for (article, product, results, data)",
    "captcha_or_challenge": "a bot check, captcha, 'are you a robot' or browser-check page",
    "access_denied": "access denied, forbidden, rate limited or blocked page",
    "login_wall": "a sign-in form, or a page asking the visitor to sign in before showing the content",
    "js_shell": "an empty application shell whose content needs JavaScript to appear",
    "not_found": (
        "a page-not-found or no-longer-available page, or an unrelated page (such as the "
        "homepage) served instead of the one requested"
    ),
    "error": "a server error or 'something went wrong' page",
}
#: Kinds a real browser can get past; the others (login, 404) it can't.
ESCALATE = {"captcha_or_challenge", "access_denied", "js_shell", "error"}

_CHALLENGE_TEXT = re.compile(
    r"captcha|verify (that )?you are (a )?human|are you a robot|not a robot|unusual traffic"
    r"|access denied|enable javascript and cookies|checking your browser|press (&amp; |& )?hold",
    re.IGNORECASE,
)
_WALLS = (
    ("Akamai challenge page", re.compile(r'id="sec-if-cpt-container"|/_sec/cp_challenge/')),
    ("Cloudflare challenge page", re.compile(r"<title>Just a moment\.\.\.</title>|_cf_chl_opt")),
)
_BLOCK_STATUSES = {401: "unauthorized", 403: "forbidden", 407: "proxy auth", 429: "rate limited"}
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_PASSWORD = re.compile(r"""<input\b[^>]*\btype\s*=\s*["']?password""", re.I)
#: A first path segment that is only a locale: /en, /en-us, /de_DE.
_LOCALE = re.compile(r"^[a-z]{2}(?:[-_][a-z]{2})?$", re.I)
#: Fast accept needs this much visible text outside links, and links can be
#: at most this share of the visible text; otherwise the decider looks. A
#: homepage served for a missing page is long but mostly navigation links.
MIN_PROSE = 1_000
MAX_LINK_SHARE = 0.6
#: A sign-in form with less text than this around it is a login wall.
LOGIN_PROSE = 400

QUESTIONS = {
    "is_content": {
        "type": "noul",
        "instructions": (
            "Is this the real content a visitor asked for, rather than a bot check, captcha, "
            "access-denied page, login wall or sign-in form, error page, an empty JavaScript app "
            "shell, or an unrelated page (such as the homepage) served instead of the one requested?"
        ),
    },
    "page_kind": {
        "type": "choice",
        "instructions": "What kind of page is this response?",
        "criteria": PAGE_KINDS,
    },
}


#: Scripts that carry the page's data for the app to render.
_STATE_SCRIPT = re.compile(
    r"__NEXT_DATA__|__NUXT(?:_DATA)?__|__APOLLO_STATE__|__PRELOADED_STATE__|__INITIAL_STATE__"
    r"|__remixContext|__staticRouterHydrationData"
)
_COMMENTED_TABLE = re.compile(r"<!--(?:(?!-->).){0,2000}?<table", re.S | re.I)
_SKELETON = re.compile(r"skeleton|shimmer|placeholder-glow|loading-(?:spinner|indicator)", re.I)
@dataclass
class Hydration:
    """What a page's HTML says about content still to come by JavaScript."""

    #: Characters of data in scripts that hand the app its state.
    state_chars: int
    #: Elements styled as loading placeholders.
    skeletons: int
    #: Tables shipped inside HTML comments, for a script to reveal.
    commented_tables: int = 0

    def suspect(self, prose: int) -> bool:
        """Whether a page judged content may be only partly rendered: many
        loading placeholders, app data far larger than the visible text, or
        tables kept in comments. Not a verdict: the text there is real, but a
        browser may show more (see `Verdict.partial`)."""
        return (
            self.skeletons >= 10
            or (self.state_chars > 20_000 and self.state_chars > 20 * max(prose, 1))
            or self.commented_tables > 0
        )

    def describe(self) -> str:
        parts = []
        if self.state_chars:
            parts.append(f"app state data: {self.state_chars} chars")
        if self.skeletons:
            parts.append(f"loading placeholders: {self.skeletons}")
        if self.commented_tables:
            parts.append(f"tables in comments: {self.commented_tables}")
        return "; ".join(parts) or "none"


@dataclass
class Verdict:
    ok: bool
    page_kind: str
    #: P(real content) from the decider; None when heuristics decided.
    p_content: float | None
    source: str  # "heuristic" | "decider" | "heuristic-fallback"
    reason: str = ""
    #: Content, but the HTML suggests a browser would show more of it.
    partial: bool = False

    @property
    def escalate(self) -> bool:
        return not self.ok and self.page_kind in ESCALATE


@dataclass
class Observed:
    """What the judge sees of a response."""

    status: int
    url: str
    html: str
    markdown: str
    content_type: str | None = None
    #: The URL that was asked for, when it differs from `url` (the final one).
    requested: str | None = None

    def title(self) -> str:
        # Amazon's <title> comes after ~55 KB of inline styles and scripts.
        match = re.search(r"<title[^>]*>(.*?)</title>", self.html[:300_000], re.I | re.S)
        return re.sub(r"\s+", " ", match.group(1)).strip()[:200] if match else ""

    def counts(self) -> tuple[int, int]:
        """(scripts, forms) in the page."""
        root = html_tree(self.html)
        if root is None:
            return 0, 0
        return len(root.findall(".//script")), len(root.findall(".//form"))

    def hydration(self) -> Hydration:
        root = html_tree(self.html)
        if root is None:
            return Hydration(0, 0)
        state_chars = 0
        for script in root.iter("script"):
            body = script.text or ""
            if _STATE_SCRIPT.search(script.get("id", "") + body[:200]) or (
                script.get("type") == "application/json" and len(body) > 1_000
            ):
                state_chars += len(body)
        skeletons = sum(1 for e in root.iter() if isinstance(e.tag, str) and _SKELETON.search(e.get("class", "")))
        commented = len(_COMMENTED_TABLE.findall(self.html))
        return Hydration(state_chars, skeletons, commented)

    def text_shape(self) -> tuple[int, float]:
        """(visible characters outside links, links' share of visible text)."""
        link_chars = sum(len(m.group(1).strip()) for m in _LINK.finditer(self.markdown))
        prose = len(" ".join(_LINK.sub(" ", self.markdown).split()))
        return prose, link_chars / max(prose + link_chars, 1)

    def password_field(self) -> bool:
        return bool(_PASSWORD.search(self.html))

    def moved(self) -> str | None:
        """How the final URL differs from the requested one in a way that can
        mean "not the page you asked for", or None.

        "root": to the same site's homepage (the classic soft 404). "up": to
        another site or a path above the requested one. "away": to a
        different section (first path segment). Slug fixes, trailing slashes
        and locale prefixes are not moves. Only "root" is telling on its
        own; the others are often real pages, so the decider looks."""
        if not self.requested:
            return None
        a, b = urlsplit(self.requested), urlsplit(self.url)
        if (a.hostname or "").removeprefix("www.") != (b.hostname or "").removeprefix("www."):
            return "up"
        want, got = _segments(a.path), _segments(b.path)
        if not want or want == got:
            return None
        if not got:
            return "root"
        if want[: len(got)] == got:
            return "up"
        return "away" if want[0] != got[0] else None


def _segments(path: str) -> list[str]:
    parts = [p for p in unquote(path).lower().split("/") if p]
    return parts[1:] if parts and _LOCALE.match(parts[0]) else parts


def heuristic(o: Observed) -> Verdict | None:
    """A verdict for the clear cases; None when the decider should look."""
    head = o.html[:30_000]
    if o.status in (404, 410):
        return Verdict(False, "not_found", None, "heuristic", f"HTTP {o.status}")
    if o.status in _BLOCK_STATUSES:
        return Verdict(
            False, "access_denied", None, "heuristic", f"HTTP {o.status} ({_BLOCK_STATUSES[o.status]})"
        )
    for reason, signature in _WALLS:
        if len(o.html) < 200_000 and signature.search(head):
            return Verdict(False, "captcha_or_challenge", None, "heuristic", reason)
    if len(o.html) < 20_000 and len(o.markdown) < 2_000 and _CHALLENGE_TEXT.search(o.html):
        return Verdict(
            False, "captcha_or_challenge", None, "heuristic", "challenge wording in a short page"
        )
    prose, link_share = o.text_shape()
    if o.password_field() and prose < LOGIN_PROSE:
        return Verdict(False, "login_wall", None, "heuristic", f"password field, {prose} chars of text")
    # Visible text, not the HTML: scripts mention "captcha" on ordinary pages.
    if (
        200 <= o.status < 300
        and prose >= MIN_PROSE
        and link_share <= MAX_LINK_SHARE
        and not o.moved()
        and not _CHALLENGE_TEXT.search(o.markdown[:5_000])
    ):
        return Verdict(True, "content", None, "heuristic", f"{prose} chars of text")
    # short or link-heavy pages, redirects elsewhere, 5xx, odd statuses: ask the decider
    return None


def mark_partial(o: Observed, v: Verdict) -> Verdict:
    """`v`, flagged `partial` when it's content whose HTML looks only partly
    rendered."""
    if v.ok and o.hydration().suspect(o.text_shape()[0]):
        v.partial = True
        v.reason += f"; may be partly rendered ({o.hydration().describe()})"
    return v


def fallback(o: Observed) -> Verdict:
    """Without the decider: little text is an app shell, a 5xx an error."""
    if o.status >= 500:
        return Verdict(False, "error", None, "heuristic-fallback", f"HTTP {o.status}")
    if o.moved() == "root":
        return Verdict(False, "not_found", None, "heuristic-fallback", f"redirected to {o.url}")
    if len(o.markdown) < 300:
        return Verdict(False, "js_shell", None, "heuristic-fallback", "almost no text")
    return Verdict(True, "content", None, "heuristic-fallback", f"{len(o.markdown)} chars of text")


def state(o: Observed, max_text: int = 3_000) -> str:
    """The compact description of a response the decider reads."""
    scripts, forms = o.counts()
    text = o.markdown.strip()[:max_text] or "(no visible text)"
    asked = f"Requested URL: {o.requested}\n" if o.requested and o.requested != o.url else ""
    return (
        f"HTTP status: {o.status}\n"
        f"{asked}"
        f"Final URL: {o.url}\n"
        f"Content-Type: {o.content_type or 'unknown'}\n"
        f"Title: {o.title() or '(none)'}\n"
        f"HTML size: {len(o.html)} chars; visible text: {len(o.markdown)} chars; "
        f"scripts: {scripts}; forms: {forms}\n"
        f"Visible text (start):\n{text}"
    )


async def ask_decider(
    http: httpx.AsyncClient, settings: Settings, state: str, questions: dict[str, Any]
) -> dict[str, Any]:
    """The System One decider's answers to `questions` about `state`."""
    r = await http.post(
        settings.codiv_url,
        headers={"Authorization": f"Bearer {settings.codiv_api_key}"},
        json={"model": settings.decider_model, "state": state, "questions": questions},
    )
    r.raise_for_status()
    return r.json()["answers"]


class Judge:
    def __init__(self, settings: Settings, http: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self._http = http or httpx.AsyncClient(timeout=settings.decider_timeout)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def assess(self, o: Observed) -> Verdict:
        return mark_partial(o, await self._assess(o))

    async def _assess(self, o: Observed) -> Verdict:
        mode = self.settings.judge_mode
        quick = None if mode == "decider" else heuristic(o)
        if quick is not None:
            return quick
        if mode == "heuristic" or not self.settings.codiv_api_key:
            return fallback(o)
        try:
            return await self.decide(o)
        except Exception as exc:  # 529, timeout, bad key: heuristics stand in
            log.warning("decider unavailable (%s); using heuristics", type(exc).__name__)
            return heuristic(o) or fallback(o)

    async def decide(self, o: Observed) -> Verdict:
        answers = await ask_decider(self._http, self.settings, state(o), QUESTIONS)
        p = float(answers["is_content"]["noul"])
        kind_answer = answers["page_kind"]
        ok = p >= self.settings.threshold
        kind = kind_answer["choice"]
        if ok:
            kind = "content"
        elif kind == "content":  # not content, but the choice says so: take the next best
            probs = dict(kind_answer.get("probabilities", {}))
            probs.pop("content", None)
            kind = max(probs, key=probs.get) if probs else "error"
        reason = f"P(content)={p:.2f}, {kind_answer['choice']} {kind_answer.get('confidence', 0):.2f}"
        return Verdict(ok, kind, p, "decider", reason)
