"""Fetch URLs through the ladder and show which rung got each page and why.

    python examples/ladder_trace.py [--judge auto|decider|heuristic] [URL ...]

Minting opens a real (headful) Chrome: on a machine without a display, run
under `xvfb-run -a`.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import time

from chromint_llamaindex.config import Settings
from chromint_llamaindex.ladder import FetchLadder

URLS = [
    "https://example.com/",
    "https://en.wikipedia.org/wiki/Headphones",
    "https://httpbin.org/status/404",
    "https://www.amazon.com/dp/B09XS7JWHH",
    "https://www.amazon.com/product-reviews/B09XS7JWHH",
    "https://search.brave.com/search?q=sony+wh-1000xm5+price",
    "https://www.bestbuy.com/site/searchpage.jsp?st=sony+wh-1000xm5",
    "https://www.walmart.com/search?q=sony+wh-1000xm5",
]


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("urls", nargs="*", default=URLS)
    ap.add_argument("--judge", choices=["auto", "decider", "heuristic"], default="auto")
    ap.add_argument("--fresh", action="store_true", help="ignore saved sessions")
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

    settings = Settings(judge_mode=args.judge)
    if args.fresh:
        settings.session_max_age = 0
    async with FetchLadder(settings) as ladder:
        rows = []
        for url in args.urls:
            start = time.monotonic()
            f = await ladder.fetch(url)
            v = f.verdict
            rows.append((
                url[:60], f.tier or "BLOCKED", v.page_kind if v else "-",
                f"{v.p_content:.2f}" if v and v.p_content is not None else "-",
                v.source if v else "-", len(f.markdown), f"{time.monotonic() - start:.1f}s",
            ))  # fmt: skip
            print(f"{url}\n    {f.trace()}   [{v.reason if v else ''}]", flush=True)
    print()
    head = ("url", "tier", "page_kind", "p", "judge", "chars", "time")
    widths = [max(len(str(r[i])) for r in [head, *rows]) for i in range(len(head))]
    for r in [head, *rows]:
        print("  ".join(str(c).ljust(w) for c, w in zip(r, widths)))


if __name__ == "__main__":
    asyncio.run(main())
