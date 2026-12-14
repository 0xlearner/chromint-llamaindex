"""Which page templates need a browser, learned from the pages themselves.

One HTTP response can't show that a table or a list is missing: the text
that is there looks finished. What does show it is the same page in a
browser. So when the ladder has both views of a page, it compares them and
remembers the answer for the page's *template* (host and path shape):
`http_ok` (HTTP had what the browser shows) or `needs_browser`. Later
pages of that template follow the answer, and a sample of them is checked
again, less often as the answer keeps holding (after Crawlee's
AdaptivePlaywrightCrawler, which re-checks ~10% of requests).

Stored as `<host>.json` in `Settings.render_memory_dir`, next to the
minted sessions.
"""

from __future__ import annotations

import json
import random
import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit

HTTP_OK, NEEDS_BROWSER = "http_ok", "needs_browser"
#: A segment that names one item rather than a section: digits, a slug,
#: an id or anything long.
_VARIABLE = re.compile(r"\d|-.*-|^[0-9a-f]{8,}$|%|^.{25,}$", re.I)
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_WORD = re.compile(r"\w+")


def template_key(url: str) -> str:
    """`host/path shape?query keys`: item segments become `{}`; the last
    segment of a path two or more deep always does (`/quote/AAPL/`,
    `/film/midsommar/`), a lone one only when it looks like an item
    (`/standings` and `/teams` are different pages)."""
    parts = urlsplit(url)
    segs = [s for s in unquote(parts.path).split("/") if s]
    shaped = ["{}" if _VARIABLE.search(s) else s.lower() for s in segs]
    if len(segs) >= 2:
        shaped[-1] = "{}"
    keys = sorted({q.split("=")[0] for q in parts.query.split("&") if q})
    host = (parts.hostname or "").removeprefix("www.")
    return f"{host}/{'/'.join(shaped)}" + (f"?{','.join(keys)}" if keys else "")


def _words(markdown: str) -> list[str]:
    return _WORD.findall(_LINK.sub(r" \1 ", markdown).lower())


_CONSENT = re.compile(r"\bcookies?\b|\bconsent\b", re.I)


def coverage(http_md: str, browser_md: str, n: int = 5) -> tuple[int, int]:
    """(words the browser shows, of those the ones in no `n`-word run of
    the HTTP text). Word runs, not lines: the two views format tables and
    spacing differently, and counters tick between fetches. Lines about
    cookies or consent are left out of the browser side: a consent dialog
    is not content HTTP missed."""
    have = set(zip(*(_words(http_md)[i:] for i in range(n))))
    seen = _words("\n".join(x for x in browser_md.splitlines() if not _CONSENT.search(x)))
    covered = [False] * len(seen)
    for i, gram in enumerate(zip(*(seen[i:] for i in range(n)))):
        if gram in have:
            for k in range(i, i + n):
                covered[k] = True
    return len(seen), covered.count(False)


def classify(http_md: str, browser_md: str) -> str | None:
    """`needs_browser` when the browser shows content HTTP mostly lacks,
    `http_ok` when HTTP has nearly all of it, None in between."""
    total, novel = coverage(http_md, browser_md)
    if total < 50:
        return None  # the browser shows little either: nothing to learn
    if novel >= 150 and novel >= 0.5 * total:
        return NEEDS_BROWSER
    if novel < 75 or novel < 0.25 * total:
        return HTTP_OK
    return None


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.")


@dataclass
class Entry:
    verdict: str
    #: Checks in a row that agreed with `verdict`.
    agree: int = 1
    #: Times a check overturned the verdict.
    flips: int = 0
    checked: float = 0.0

    def recheck(self) -> float:
        """How likely the next page of this template is checked again."""
        return max(0.05, 0.5 / self.agree) if self.flips == 0 else max(0.2, 0.5 / self.agree)


class RenderMemory:
    def __init__(self, folder: Path, rng: random.Random | None = None) -> None:
        self.folder = folder
        self.rng = rng or random.Random()
        self._hosts: dict[str, dict[str, Entry]] = {}

    def _load(self, host: str) -> dict[str, Entry]:
        if host not in self._hosts:
            path = self.folder / f"{host}.json"
            entries: dict[str, Entry] = {}
            if path.exists():
                try:
                    entries = {k: Entry(**v) for k, v in json.loads(path.read_text()).items()}
                except (ValueError, TypeError):
                    entries = {}
            self._hosts[host] = entries
        return self._hosts[host]

    def get(self, url: str) -> Entry | None:
        return self._load(_host(url)).get(template_key(url))

    def should_check(self, url: str, suspect: bool, mode: str = "suspect") -> bool:
        """Whether to load this HTTP-accepted page in the browser too.

        A new template is checked when the page looks partly rendered
        (`suspect`), and beyond that by `mode`: "new" checks every new
        template; "host" checks it when the host has no checks yet or has
        a template that needed the browser (sites tend to build all their
        pages one way); "suspect" checks nothing more. Known `http_ok`
        templates: a falling sample. Known `needs_browser` ones: always."""
        entry = self.get(url)
        if entry is None:
            if suspect or mode == "new":
                return True
            if mode == "host":
                known = self._load(_host(url)).values()
                return not known or any(e.verdict == NEEDS_BROWSER for e in known)
            return False
        if entry.verdict == NEEDS_BROWSER:
            return True
        return suspect or self.rng.random() < entry.recheck()

    def record(self, url: str, verdict: str) -> Entry:
        host = _host(url)
        entries = self._load(host)
        key = template_key(url)
        entry = entries.get(key)
        if entry is None:
            entry = entries[key] = Entry(verdict)
        elif entry.verdict == verdict:
            entry.agree += 1
        else:
            entry.verdict, entry.agree, entry.flips = verdict, 1, entry.flips + 1
        entry.checked = time.time()
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / f"{host}.json").write_text(
            json.dumps({k: asdict(v) for k, v in entries.items()}, indent=1)
        )
        return entry
