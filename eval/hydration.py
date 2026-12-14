"""Does the judge notice when plain HTTP got the page's shell but not its
content (the content arrives by JavaScript)? A set of pages fetched twice,
over HTTP and in the browser, labeled by what the browser shows that HTTP
didn't.

    python eval/hydration.py fetch      # HTTP + browser for every URL
    python eval/hydration.py expand     # + up to 4 pages of each seed's template
    python eval/hydration.py label      # labels from the two views, review.csv
    python eval/hydration.py evaluate   # judges on the HTTP responses, dev and test
    python eval/hydration.py crawl      # the ladder's render policies over each site's pages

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
from chromint_llamaindex.rendermemory import HTTP_OK, NEEDS_BROWSER, RenderMemory, coverage, template_key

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
#: More of the kinds that render partly: sports tables, quotes, travel,
#: listings, media and stores (2026-12-14, for several pages per template).
SPA_MORE = [
    "https://www.espn.com/nfl/standings", "https://www.nfl.com/standings/", "https://www.mlb.com/standings",
    "https://www.nhl.com/standings", "https://www.bbc.com/sport/football/premier-league/table",
    "https://www.skysports.com/premier-league-table", "https://www.fotmob.com/leagues/47/table/premier-league",
    "https://www.sofascore.com/football", "https://www.cricbuzz.com/cricket-match/live-scores",
    "https://fbref.com/en/comps/9/Premier-League-Stats", "https://www.cbssports.com/nba/standings/",
    "https://www.nasdaq.com/market-activity/stocks/aapl", "https://www.cnbc.com/quotes/AAPL",
    "https://stockanalysis.com/stocks/aapl/", "https://www.morningstar.com/stocks/xnas/aapl/quote",
    "https://www.google.com/finance/quote/AAPL:NASDAQ", "https://coinmarketcap.com/",
    "https://www.hostelworld.com/st/hostels/europe/portugal/lisbon/", "https://www.trivago.com/",
    "https://www.rome2rio.com/s/Lisbon/Porto", "https://www.hotels.com/de1688155/hotels-lisbon-portugal/",
    "https://www.apartments.com/austin-tx/", "https://www.trulia.com/TX/Austin/",
    "https://www.cars.com/shopping/results/?stock_type=used&makes[]=toyota",
    "https://www.carvana.com/cars/toyota", "https://www.autotrader.com/cars-for-sale/austin-tx",
    "https://www.ziprecruiter.com/Jobs/Software-Engineer", "https://www.metacritic.com/browse/game/",
    "https://genius.com/artists/Taylor-swift", "https://music.apple.com/us/artist/taylor-swift/159260351",
    "https://podcasts.apple.com/us/genre/podcasts/id26", "https://www.deezer.com/en/channels/explore",
    "https://www.imdb.com/title/tt0111161/", "https://www.asos.com/us/men/shoes-boots-sneakers/cat/?cid=4209",
    "https://www.nordstrom.com/browse/men/clothing/shirts", "https://www.gap.com/browse/category.do?cid=1066503",
    "https://www.aliexpress.us/w/wholesale-headphones.html", "https://www.shein.com/Men-Shirts-c-1980.html",
    "https://www.accuweather.com/en/us/boston/02108/weather-forecast/348735",
    "https://www.wunderground.com/forecast/us/ma/boston", "https://www.windy.com/",
    "https://react.dev/learn", "https://angular.dev/overview", "https://docs.github.com/en/get-started",
    "https://www.npmjs.com/search?q=react", "https://crates.io/crates/serde", "https://hub.docker.com/_/python",
    "https://www.reddit.com/r/headphones/top/", "https://bsky.app/profile/nasa.gov",
    "https://mastodon.social/explore", "https://www.threads.com/@nasa",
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
    return list(dict.fromkeys(urls + SPA + SPA_MORE))


def read_rows() -> dict[str, dict]:
    """Every fetched row by URL (the file is appended to; the last row wins)."""
    rows: dict[str, dict] = {}
    if not OUT.exists():
        return rows
    try:
        for line in gzip.open(OUT, "rt"):
            r = json.loads(line)
            rows[r["url"]] = r
    except (EOFError, OSError, ValueError):
        pass  # a row still being written by a running fetch
    return rows


def _segments(url: str) -> tuple[str, ...]:
    return tuple(x for x in urlsplit(url).path.split("/") if x)


def template_of(url: str) -> str:
    """The group `siblings` puts `url` in: host, depth, all segments but
    the last, query keys."""
    parts = urlsplit(url)
    segs = _segments(url)
    keys = sorted(q.split("=")[0] for q in parts.query.split("&") if q)
    return f"{(parts.hostname or '').removeprefix('www.')}/{'/'.join(segs[:-1])}/{{{len(segs)}}}?{','.join(keys)}"


def siblings(seed: str, browser_md: str, k: int = 4) -> list[str]:
    """Up to `k` other pages of the seed's template, from the rendered
    seed's links: same host, same path depth, same segments except the
    last, same query keys. A seed with no siblings (a homepage, a single
    standings page) gives the biggest such group among its links instead,
    so each site still contributes several pages of one template."""
    host = (urlsplit(seed).hostname or "").removeprefix("www.")
    groups: dict[tuple, list[str]] = {}
    for m in re.finditer(r"\]\((https?://[^)\s]+)\)", browser_md):
        url = m.group(1).split("#")[0]
        parts = urlsplit(url)
        if (parts.hostname or "").removeprefix("www.") != host:
            continue
        segs = _segments(url)
        if len(segs) < 2:  # /teams, /standings, /about: different pages, not a template
            continue
        query_keys = tuple(sorted(q.split("=")[0] for q in parts.query.split("&") if q))
        groups.setdefault((len(segs), segs[:-1], query_keys), []).append(url)
    seed_segs = _segments(seed)
    seed_keys = tuple(sorted(q.split("=")[0] for q in urlsplit(seed).query.split("&") if q))
    own = groups.get((len(seed_segs), seed_segs[:-1], seed_keys), []) if len(seed_segs) >= 2 else []
    pick = [u for u in dict.fromkeys(own) if _segments(u) != seed_segs]
    if len(pick) < 2:  # no template around the seed: the biggest group of its links
        best = max((list(dict.fromkeys(g)) for g in groups.values()), key=len, default=[])
        pick = best if len(best) >= 3 else []
    random_pick = sorted(pick, key=lambda u: hashlib.sha256(u.encode()).hexdigest())
    return random_pick[:k]


# ---- fetch ------------------------------------------------------------------


async def fetch_urls(urls: dict[str, dict]) -> None:
    """Fetch each URL over HTTP and in the browser; `urls` maps each to
    extra fields for its row. Rows are appended as they finish, so an
    interrupted run keeps what it got."""
    have = {u for u, r in read_rows().items()
            if r.get("http") and r.get("browser") and "error" not in r["browser"]}
    todo = [u for u in urls if u not in have]
    print(f"{len(urls)} URLs, {len(urls) - len(todo)} done, {len(todo)} to fetch", flush=True)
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
        row = {"url": url, "split": host_split(url), **urls[url], "http": h, "browser": b}
        with gzip.open(OUT, "at") as f:  # one gzip member per row
            f.write(json.dumps(row) + "\n")
        done += 1
        if done % 20 == 0:
            print(f"{done}/{len(todo)}", flush=True)
        return row

    try:
        got = await asyncio.gather(*(one(u) for u in todo))
    finally:
        await ladder.aclose()
    print(f"{len(got)} fetched; browser errors: {sum('error' in r['browser'] for r in got)}, "
          f"http errors: {sum('error' in r['http'] for r in got)}")


async def fetch() -> None:
    await fetch_urls({u: {} for u in candidates()})


async def expand() -> None:
    """Fetch up to 4 sibling pages of each seed's template."""
    rows = read_rows()
    urls: dict[str, dict] = {}
    for seed, r in rows.items():
        if r.get("seed") or "error" in r.get("browser", {"error": 1}):
            continue
        for url in siblings(seed, r["browser"]["markdown"]):
            if url not in rows:
                urls.setdefault(url, {"seed": seed, "template": template_of(url)})
    print(f"{len(urls)} sibling pages from {len({v['seed'] for v in urls.values()})} seeds")
    await fetch_urls(urls)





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


compare = coverage  # the library's comparator (rendermemory.py)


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
    rows = list(read_rows().values())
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
    rows = read_rows()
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


def crawl() -> None:
    """Replay each site's pages in fetch order (seed, then its template's
    siblings) through the ladder's policies, with the labels standing in
    for the HTTP-vs-browser comparison a check would make. Run `evaluate`
    first: it fills the decider cache this reads."""
    import random
    import tempfile

    rows = read_rows()
    order = {u: i for i, u in enumerate(rows)}
    labels = {x["url"]: x for x in map(json.loads, (DATA / "hydration_labels.jsonl").open())
              if x["label"] in ("shell", "complete")}
    cache_path = DATA / "hydration_decider.jsonl"
    cache = {e["key"]: e for e in map(json.loads, cache_path.open())} if cache_path.exists() else {}

    def verdict(url: str) -> Verdict:
        h = rows[url]["http"]
        o = Observed(h["status"], h["final_url"], h["html"], h["markdown"], h["content_type"], requested=url)
        q = heuristic(o)
        d = cache.get(shown(o))
        v = q or (Verdict(bool(d["ok"]), d["page_kind"], d["p_content"], "decider") if d else fallback(o))
        return mark_partial(o, Verdict(v.ok, v.page_kind, v.p_content, v.source, v.reason))

    pages = sorted(labels, key=lambda u: (urlsplit(u).hostname or "", rows[u].get("seed") is not None, order[u]))
    verdicts = {u: verdict(u) for u in pages}
    policies = {"judge only": None, "partial flag": None, "memory: suspect": "suspect",
                "memory: host": "host", "memory: new": "new"}
    for split in ("dev", "test"):
        sub = [u for u in pages if labels[u]["split"] == split]
        n_shell = sum(labels[u]["label"] == "shell" for u in sub)
        print(f"\n== {split}: {len(sub)} pages ({n_shell} shells), "
              f"{len({template_key(u) for u in sub})} templates ==")
        for policy in policies:
            mem = RenderMemory(Path(tempfile.mkdtemp()), random.Random(0))
            seen: set[str] = set()
            t = {k: [0, 0] for k in ("shell_cold", "shell_warm", "complete_cold", "complete_warm")}
            visits = 0
            missed = []
            for u in sub:
                truth, v = labels[u]["label"], verdicts[u]
                warm = template_key(u) in seen
                seen.add(template_key(u))
                if not v.ok:
                    browser = v.page_kind in ESCALATE
                elif policy == "judge only":
                    browser = False
                elif policy == "partial flag":
                    browser = v.partial
                else:
                    browser = mem.should_check(u, v.partial, policies[policy])
                    if browser:
                        mem.record(u, NEEDS_BROWSER if truth == "shell" else HTTP_OK)
                visits += browser
                cell = t[f"{truth}_{'warm' if warm else 'cold'}"]
                cell[1] += 1
                cell[0] += browser  # shells: reached the browser; complete: a visit for nothing
                if truth == "shell" and not browser:
                    missed.append(("warm " if warm else "cold ") + u[:70])
            shells = t["shell_cold"][0] + t["shell_warm"][0]
            extra = t["complete_cold"][0] + t["complete_warm"][0]
            n_complete = t["complete_cold"][1] + t["complete_warm"][1]
            print(f"{policy:16} shells to browser {shells}/{n_shell} "
                  f"(cold {t['shell_cold'][0]}/{t['shell_cold'][1]}, warm {t['shell_warm'][0]}/{t['shell_warm'][1]}); "
                  f"complete visited {extra}/{n_complete} ({100 * extra / max(n_complete, 1):.0f}%; "
                  f"cold {t['complete_cold'][0]}/{t['complete_cold'][1]}, warm {t['complete_warm'][0]}/{t['complete_warm'][1]}); "
                  f"browser visits {visits}/{len(sub)}")
            if split == "dev" and policy.startswith("memory"):
                for m in missed:
                    print("    missed:", m)


if __name__ == "__main__":
    step = sys.argv[1] if len(sys.argv) > 1 else ""
    if step == "fetch":
        asyncio.run(fetch())
    elif step == "expand":
        asyncio.run(expand())
    elif step == "label":
        label()
    elif step == "evaluate":
        asyncio.run(evaluate())
    elif step == "crawl":
        crawl()
    else:
        print(__doc__)
