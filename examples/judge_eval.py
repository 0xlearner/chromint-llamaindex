"""Rules vs System One: judge a labeled set of real responses both ways.

    python examples/judge_eval.py

Each URL is fetched once over plain HTTP (no browser), then judged by the
heuristics alone (what they'd decide with no decider) and by the decider
alone. The label is what a person sees on that page.
"""

from __future__ import annotations

import asyncio
import time

from chromint.http import Client

from chromint_llamaindex.config import Settings
from chromint_llamaindex.content import to_markdown
from chromint_llamaindex.judge import Judge, Observed, fallback, heuristic

# (url, identity OS, expected page kind)
CASES = [
    ("https://example.com/", "linux", "content"),
    ("https://en.wikipedia.org/wiki/Headphones", "linux", "content"),
    ("https://www.amazon.com/dp/B09XS7JWHH", "linux", "content"),
    ("https://www.amazon.com/dp/B09XS7JWHH", "windows", "captcha_or_challenge"),
    ("https://www.amazon.com/product-reviews/B09XS7JWHH", "linux", "login_wall"),
    ("https://www.walmart.com/search?q=sony+wh-1000xm5", "linux", "content"),
    ("https://www.zillow.com/homes/for_sale/Austin,-TX_rb/", "linux", "content"),
    ("https://www.soundguys.com/sony-wh-1000xm5-review-71783/", "linux", "content"),
    ("https://www.etsy.com/search?q=headphone+stand", "linux", "access_denied"),
    ("https://camelcamelcamel.com/product/B09XS7JWHH", "linux", "access_denied"),
    ("https://httpbin.org/status/404", "linux", "not_found"),
    ("https://www.soundguys.com/sony-wh-1000xm5-review-68707/", "linux", "not_found"),
]
#: Kinds that mean the same thing for the ladder's decision.
SAME = {frozenset({"captcha_or_challenge", "access_denied"})}


def agrees(got: str, want: str) -> bool:
    return got == want or any({got, want} <= pair for pair in SAME)


async def main() -> None:
    settings = Settings(judge_mode="decider")
    judge = Judge(settings)
    clients = {os: Client(chrome="latest", os=os, timeout=30) for os in ("linux", "windows")}
    rows, score = [], {"rules": 0, "decider": 0, "rules_ok": 0, "decider_ok": 0}
    for url, os, want in CASES:
        r = await clients[os].get(url)
        text = r.text()
        o = Observed(r.status, r.url, text, to_markdown(text, r.header("content-type"), r.url))
        quick = heuristic(o)
        rules = quick or fallback(o)
        start = time.monotonic()
        model = await judge.decide(o)
        took = time.monotonic() - start
        for name, v in (("rules", rules), ("decider", model)):
            score[name] += agrees(v.page_kind, want)
            score[f"{name}_ok"] += v.ok == (want == "content")
        rows.append((
            url.split("//", 1)[1][:48] + ("" if os == "linux" else f" ({os})"), r.status, want,
            f"{rules.page_kind}{'' if quick else '*'}", model.page_kind, f"{model.p_content:.2f}",
            f"{took:.1f}s",
        ))  # fmt: skip
        print(*rows[-1], sep="  ", flush=True)
    await judge.aclose()
    head = ("page", "status", "label", "rules", "decider", "P(content)", "decider time")
    widths = [max(len(str(r[i])) for r in [head, *rows]) for i in range(len(head))]
    print()
    for r in [head, *rows]:
        print("  ".join(str(c).ljust(w) for c, w in zip(r, widths)))
    n = len(CASES)
    print(f"\n* = rules weren't sure (they'd ask the decider); shown is their no-decider fallback")
    print(f"page kind right:    rules {score['rules']}/{n}   decider {score['decider']}/{n}")
    print(f"content-or-not right: rules {score['rules_ok']}/{n}   decider {score['decider_ok']}/{n}")


if __name__ == "__main__":
    asyncio.run(main())
