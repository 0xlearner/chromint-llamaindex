"""Is this response the page, or something in the way?

Cheap heuristics settle the clear cases; a System One decision model
(pplx-decider on codiv.ai) answers the rest with calibrated probabilities.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

import httpx

from .config import Settings
from .parsing import html_tree

log = logging.getLogger(__name__)

PAGE_KINDS = {
    "content": "the real page content a visitor asked for (article, product, results, data)",
    "captcha_or_challenge": "a bot check, captcha, 'are you a robot' or browser-check page",
    "access_denied": "access denied, forbidden, rate limited or blocked page",
    "login_wall": "a page asking the visitor to sign in before showing the content",
    "js_shell": "an empty application shell whose content needs JavaScript to appear",
    "not_found": "a page-not-found or no-longer-available page",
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

QUESTIONS = {
    "is_content": {
        "type": "noul",
        "instructions": (
            "Is this the real content a visitor asked for, rather than a bot check, captcha, "
            "access-denied page, login wall, error page or an empty JavaScript app shell?"
        ),
    },
    "page_kind": {
        "type": "choice",
        "instructions": "What kind of page is this response?",
        "criteria": PAGE_KINDS,
    },
}


@dataclass
class Verdict:
    ok: bool
    page_kind: str
    #: P(real content) from the decider; None when heuristics decided.
    p_content: float | None
    source: str  # "heuristic" | "decider" | "heuristic-fallback"
    reason: str = ""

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
    # Visible text, not the HTML: scripts mention "captcha" on ordinary pages.
    if 200 <= o.status < 300 and len(o.markdown) >= 2_000 and not _CHALLENGE_TEXT.search(
        o.markdown[:5_000]
    ):
        return Verdict(True, "content", None, "heuristic", f"{len(o.markdown)} chars of text")
    return None  # short pages, 5xx, odd statuses: ask the decider


def fallback(o: Observed) -> Verdict:
    """Without the decider: little text is an app shell, a 5xx an error."""
    if o.status >= 500:
        return Verdict(False, "error", None, "heuristic-fallback", f"HTTP {o.status}")
    if len(o.markdown) < 300:
        return Verdict(False, "js_shell", None, "heuristic-fallback", "almost no text")
    return Verdict(True, "content", None, "heuristic-fallback", f"{len(o.markdown)} chars of text")


def state(o: Observed, max_text: int = 3_000) -> str:
    """The compact description of a response the decider reads."""
    scripts, forms = o.counts()
    text = o.markdown.strip()[:max_text] or "(no visible text)"
    return (
        f"HTTP status: {o.status}\n"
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
