"""Does the judge notice when plain HTTP got the page's shell but not its
content (the content arrives by JavaScript)? A set of pages fetched twice,
over HTTP and in the browser, labeled by what the browser shows that HTTP
didn't.

    python eval/hydration.py fetch      # HTTP + browser for every URL
    python eval/hydration.py label      # labels from the two views, review.csv
    python eval/hydration.py evaluate   # judges on the HTTP responses, dev and test

The URLs: every eval response that was a 2xx page of content or an app
shell (the pages Brave ranked and the curated ones), plus pages of sites
built as JavaScript apps. Hosts are split in two by a hash: rules are tuned
on `dev` only, and `test` is the held-out number.

Labels, for the HTTP response:
  shell    - the browser shows the page's content and HTTP has little of it
             (the ladder should escalate)
  complete - HTTP already has what the browser shows (accept)
  unsure   - in between; goes to review, excluded until a person decides
  excluded - HTTP was walled or failed, or the browser didn't get the page
Human corrections go in eval/data/hydration_corrections.jsonl
({"url": ..., "label": ...}) and override.
"""

from __future__ import annotations

import asyncio
import csv
import gzip
import hashlib
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

from chromint import ChromintError
from chromint.http import Client

from chromint_llamaindex.config import Settings
from chromint_llamaindex.content import to_markdown
from chromint_llamaindex.judge import ESCALATE, Judge, Observed, Verdict, fallback, heuristic, mark_partial
from chromint_llamaindex.ladder import FetchLadder
from chromint_llamaindex.pool import HostPool, retrying

sys.path.insert(0, str(Path(__file__).parent))
from evaluate import shown, wilson  # noqa: E402

DATA = Path(__file__).parent / "data"
OUT = DATA / "hydration.jsonl.gz"
#: Sites built as JavaScript apps: listings, dashboards, stores and media
#: whose public pages render (some of) their content in the browser.
SPA = [
    "https://www.airbnb.com/s/Lisbon/homes", "https://www.target.com/s?searchTerm=headphones",
    "https://www.homedepot.com/s/cordless%20drill", "https://www.lowes.com/search?searchTerm=cordless+drill",
    "https://www.ikea.com/us/en/search/?q=desk", "https://www.zara.com/us/en/man-shirts-l737.html",
    "https://www.uniqlo.com/us/en/men/tops", "https://www.adidas.com/us/men-shoes",
    "https://www.wayfair.com/keyword.php?keyword=desk", "https://www.chewy.com/b/dog-food-288",
    "https://www.sephora.com/shop/moisturizing-cream-oils-mists", "https://www.newegg.com/p/pl?d=headphones",
    "https://www.bhphotovideo.com/c/buy/headphones/ci/12240", "https://www.costco.com/headphones.html",
    "https://www.ebay.com/sch/i.html?_nkw=headphones", "https://www.kickstarter.com/discover/advanced",
    "https://www.producthunt.com/", "https://huggingface.co/models", "https://www.npmjs.com/package/react",
    "https://dribbble.com/shots/popular", "https://www.behance.net/galleries", "https://www.twitch.tv/directory",
    "https://soundcloud.com/discover", "https://www.imdb.com/chart/top/",
    "https://www.rottentomatoes.com/browse/movies_in_theaters", "https://www.nba.com/standings",
    "https://www.premierleague.com/tables", "https://www.flashscore.com/", "https://www.livescore.com/en/",
    "https://www.coingecko.com/", "https://www.coinbase.com/explore", "https://www.binance.com/en/markets/overview",
    "https://finance.yahoo.com/quote/AAPL/", "https://www.marketwatch.com/investing/stock/aapl",
    "https://www.tradingview.com/symbols/BTCUSD/", "https://weather.com/weather/today/l/Boston+MA",
    "https://www.flightradar24.com/data/airports/bos", "https://www.kayak.com/explore/BOS-anywhere",
    "https://www.expedia.com/Lisbon.d6000441.Destination-Travel-Guides",
    "https://www.tripadvisor.com/Attractions-g189158-Activities-Lisbon_Lisbon_District_Central_Portugal.html",
    "https://www.yelp.com/search?find_desc=pizza&find_loc=Boston%2C+MA", "https://www.redfin.com/city/1826/MA/Boston",
    "https://www.realtor.com/realestateandhomes-search/Austin_TX", "https://www.figma.com/community",
    "https://www.canva.com/templates/", "https://vercel.com/templates", "https://www.notion.com/templates",
    "https://github.com/trending", "https://news.ycombinator.com/", "https://pypi.org/project/requests/",
    "https://www.duolingo.com/courses", "https://www.coursera.org/browse/data-science",
    "https://www.udemy.com/courses/development/", "https://www.khanacademy.org/math/algebra",
    "https://letterboxd.com/films/popular/", "https://www.goodreads.com/genres/science-fiction",
    "https://www.discogs.com/search/?q=miles+davis&type=all", "https://www.bandcamp.com/discover",
    "https://www.etsy.com/c/home-and-living", "https://www.allrecipes.com/recipes/17562/dinner/",
]


def host_split(url: str) -> str:
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    return "dev" if hashlib.sha256(host.encode()).digest()[0] % 2 == 0 else "test"


def candidates() -> list[str]:
    urls: list[str] = []
    labels = {x["url"]: x.get("label") for x in map(json.loads, (DATA / "labels.jsonl").open())}
    for r in map(json.loads, gzip.open(DATA / "responses.jsonl.gz", "rt")):
        if r.get("stratum") in ("result", "curated") and labels.get(r["url"]) in ("content", "js_shell"):
            urls.append(r["url"])
    return list(dict.fromkeys(urls + SPA))


# ---- fetch ------------------------------------------------------------------


async def fetch() -> None:
    urls = candidates()
    have = {}
    if OUT.exists():
        have = {r["url"]: r for r in map(json.loads, gzip.open(OUT, "rt"))
                if r.get("http") and r.get("browser") and "error" not in r["browser"]}
    todo = [u for u in urls if u not in have]
    print(f"{len(urls)} URLs, {len(have)} done, {len(todo)} to fetch", flush=True)
    client = Client(chrome="latest", os=Settings().os, timeout=20, max_body=4 << 20)
    pool = HostPool(max_concurrency=8, per_host=1, interval=1.0)
    # Heuristic judge: the browser's own verdicts aren't used, only its page.
    ladder = FetchLadder(Settings(judge_mode="heuristic"))
    never = re.compile(r"(?!x)x")  # wait the full time: lazy parts load
    # One URL at a time per browser tab, its HTTP fetch just before its
    # browser visit: the two views seconds apart, and the timeout below
    # counting the visit, not the queue.
    gate = asyncio.Semaphore(Settings().browser_tabs)
    done = 0

    async def http(url: str) -> dict:
        host = urlsplit(url).hostname or ""
        try:
            async def get():
                async with pool.slot(host):
                    return await client.get(url)
            r = await retrying(get, attempts=3)
            html, ct = r.text(), r.header("content-type")
            return {"status": r.status, "final_url": r.url, "content_type": ct, "html": html,
                    "markdown": await asyncio.to_thread(to_markdown, html, ct, r.url)}
        except ChromintError as exc:
            return {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}

    async def browser(url: str) -> dict:
        try:
            f = await asyncio.wait_for(ladder.render(url, until=never, wait=8.0), timeout=90)
        except (ChromintError, asyncio.TimeoutError) as exc:
            return {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}
        if f.tier is None and not f.html:
            return {"error": f.trace()}
        return {"final_url": f.final_url, "html": f.html, "markdown": f.markdown}

    async def one(url: str) -> dict:
        nonlocal done
        async with gate:
            h = await http(url)
            b = await browser(url)
        done += 1
        if done % 20 == 0:
            print(f"{done}/{len(todo)}", flush=True)
        return {"url": url, "split": host_split(url), "http": h, "browser": b}

    try:
        got = await asyncio.gather(*(one(u) for u in todo))
    finally:
        await ladder.aclose()
    rows = list(have.values()) + got
    with gzip.open(OUT, "wt") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    print(f"{len(rows)} rows; browser errors: {sum('error' in r['browser'] for r in rows)}, "
          f"http errors: {sum('error' in r['http'] for r in rows)}")


# ---- label ------------------------------------------------------------------

_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")


def lines(markdown: str) -> list[str]:
    """Visible lines (link texts kept, URLs dropped) of 20+ characters."""
    out = []
    for line in markdown.splitlines():
        line = " ".join(_LINK.sub(r"\1", line).replace("#", " ").replace("*", " ").split())
        if len(line) >= 20:
            out.append(line)
    return out


def words(markdown: str) -> list[str]:
    """The visible words, lowercased, markup and URLs dropped."""
    return re.findall(r"\w+", _LINK.sub(r" \1 ", markdown).lower())


def compare(http_md: str, browser_md: str, n: int = 5) -> tuple[int, int]:
    """(words of browser text, of those the ones in no 5-word run HTTP has).

    Word runs, not lines: the two views format tables and spacing
    differently, and counters (points, prices) tick between fetches."""
    have = set(zip(*(words(http_md)[i:] for i in range(n))))
    seen = words(browser_md)
    covered = [False] * len(seen)
    for i, gram in enumerate(zip(*(seen[i:] for i in range(n)))):
        if gram in have:
            for k in range(i, i + n):
                covered[k] = True
    return len(seen), covered.count(False)


def auto_label(r: dict) -> tuple[str, str]:
    h, b = r["http"], r["browser"]
    if "error" in h or "error" in b:
        return "excluded", "fetch failed"
    o = Observed(h["status"], h["final_url"], h["html"], h["markdown"], h["content_type"], requested=r["url"])
    walled = heuristic(o)
    if not 200 <= h["status"] < 300 or (walled and walled.page_kind in ("captcha_or_challenge", "access_denied")):
        return "excluded", f"HTTP walled ({h['status']})"
    bo = Observed(200, b["final_url"], b["html"], b["markdown"], "text/html")
    bv = heuristic(bo) or fallback(bo)
    if bv.page_kind in ("captcha_or_challenge", "access_denied", "login_wall", "not_found"):
        return "excluded", f"browser got {bv.page_kind}"
    total, novel = compare(h["markdown"], b["markdown"])
    why = f"browser {total} words, {novel} not in HTTP"
    if total < 50:
        return "excluded", why + " (browser shows little either)"
    if novel >= 150 and novel >= 0.5 * total:
        return "shell", why
    if novel < 75 or novel < 0.25 * total:
        return "complete", why
    return "unsure", why


def label() -> None:
    rows = [json.loads(x) for x in gzip.open(OUT, "rt")]
    corrections = {}
    path = DATA / "hydration_corrections.jsonl"
    if path.exists():
        corrections = {c["url"]: (c["label"], c.get("by", "human")) for c in map(json.loads, path.open())}
    out, counts = [], {}
    for r in rows:
        lab, why = auto_label(r)
        if r["url"] in corrections:
            lab, by = corrections[r["url"]]
            why = f"reviewed by {by}"
        out.append({"url": r["url"], "split": r["split"], "label": lab, "why": why})
        counts[(r["split"], lab)] = counts.get((r["split"], lab), 0) + 1
    with (DATA / "hydration_labels.jsonl").open("w") as f:
        for x in out:
            f.write(json.dumps(x) + "\n")
    with (DATA / "hydration_review.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["url", "split", "label", "why", "http_start", "browser_start", "correct_label"])
        by = {r["url"]: r for r in rows}
        for x in out:
            if x["label"] in ("shell", "unsure"):
                r = by[x["url"]]
                w.writerow([x["url"], x["split"], x["label"], x["why"],
                            " | ".join(lines(r["http"]["markdown"]))[:400],
                            " | ".join(lines(r["browser"]["markdown"]))[:400], ""])
    for k in sorted(counts):
        print(k, counts[k])


# ---- evaluate ---------------------------------------------------------------


async def evaluate() -> None:
    rows = {r["url"]: r for r in map(json.loads, gzip.open(OUT, "rt"))}
    labels = [x for x in map(json.loads, (DATA / "hydration_labels.jsonl").open())
              if x["label"] in ("shell", "complete")]
    obs = {}
    for x in labels:
        h = rows[x["url"]]["http"]
        obs[x["url"]] = Observed(h["status"], h["final_url"], h["html"], h["markdown"], h["content_type"],
                                 requested=x["url"])
    cache_path = DATA / "hydration_decider.jsonl"
    cache = {e["key"]: e for e in map(json.loads, cache_path.open())} if cache_path.exists() else {}
    judge = Judge(Settings(judge_mode="decider"))
    gate = asyncio.Semaphore(3)

    async def ask(url: str) -> None:
        key = shown(obs[url])
        if key in cache:
            return
        async with gate:
            for attempt in range(5):
                try:
                    v = await judge.decide(obs[url])
                except Exception:
                    await asyncio.sleep(5 * (attempt + 1))
                    continue
                cache[key] = {"key": key, "url": url, "page_kind": v.page_kind, "ok": v.ok, "p_content": v.p_content}
                with cache_path.open("a") as f:
                    f.write(json.dumps(cache[key]) + "\n")
                return

    await asyncio.gather(*(ask(u) for u in obs))
    await judge.aclose()

    def action(kind: str) -> str:
        return "escalate" if kind in ESCALATE else "accept" if kind == "content" else "stop"

    def verdict(j: str, o: Observed) -> Verdict:
        q = heuristic(o)
        d = cache.get(shown(o), {})
        model = Verdict(bool(d.get("ok")), d.get("page_kind", "error"), d.get("p_content"), "decider")
        v = {"rules": q or fallback(o), "decider": model, "auto": q or model}[j]
        return mark_partial(o, Verdict(v.ok, v.page_kind, v.p_content, v.source, v.reason))

    # A shell is handled when the ladder goes to the browser: escalated, or
    # accepted but flagged partial (rendered when CHROMINT_RENDER_PARTIAL is on).
    # A complete page is handled when accepted; flagged partial, it costs a
    # browser visit but loses nothing.
    for split in ("dev", "test", "all"):
        sub = [x for x in labels if split == "all" or x["split"] == split]
        if not sub:
            continue
        shells = [x for x in sub if x["label"] == "shell"]
        complete = [x for x in sub if x["label"] == "complete"]
        print(f"\n== {split}: {len(sub)} pages, {len(shells)} shells ==")
        for j in ("rules", "decider", "auto"):
            vs = {x["url"]: verdict(j, obs[x["url"]]) for x in sub}
            escalated = sum(action(vs[x["url"]].page_kind) == "escalate" for x in shells)
            flagged = sum(vs[x["url"]].ok and vs[x["url"]].partial for x in shells)
            accepted = sum(vs[x["url"]].ok for x in complete)
            extra = sum(vs[x["url"]].ok and vs[x["url"]].partial for x in complete)
            lo, hi = wilson(escalated + flagged, len(shells))
            print(f"{j:8} shells to the browser {escalated + flagged}/{len(shells)} "
                  f"(escalated {escalated}, flagged partial {flagged}; 95% CI {100 * lo:.0f}–{100 * hi:.0f}%)"
                  f"  without the flag {escalated}/{len(shells)};  complete accepted {accepted}/{len(complete)}, "
                  f"of them rendered for nothing {extra}")
            if split != "all":
                for x in sub:
                    v = vs[x["url"]]
                    if x["label"] == "shell" and v.ok and not v.partial:
                        print(f"    shell missed: {x['url'][:70]}")
                    if x["label"] == "complete" and not v.ok:
                        print(f"    complete refused ({v.page_kind}): {x['url'][:70]}")


if __name__ == "__main__":
    step = sys.argv[1] if len(sys.argv) > 1 else ""
    if step == "fetch":
        asyncio.run(fetch())
    elif step == "label":
        label()
    elif step == "evaluate":
        asyncio.run(evaluate())
    else:
        print(__doc__)
