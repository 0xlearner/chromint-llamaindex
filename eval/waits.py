"""How long should the browser wait before reading a page?

One visit per page records the page's visible text over time: when
`context.open` returns, after the ladder's network-quiet wait (`_settle`,
what the ladder reads today), then, after one scroll, every half second
for 15 s. Wait policies are then replayed offline on that timeline:
which text each would have read, and when.

Pages: the hydration set's shells and a sample of its complete pages.

    python eval/waits.py record     # browser, resumable
    python eval/waits.py analyze

Data: eval/data/waits.jsonl.gz (not committed: third-party text).
"""
from __future__ import annotations

import asyncio
import gzip
import json
import random
import statistics
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).parent))

from chromint import ChromintError  # noqa: E402

from chromint_llamaindex.config import Settings  # noqa: E402
from chromint_llamaindex.ladder import FetchLadder, _settle  # noqa: E402
from chromint_llamaindex.rendermemory import coverage  # noqa: E402
from hydration import DATA  # noqa: E402

OUT = DATA / "waits.jsonl.gz"
POLL, HORIZON = 0.5, 15.0


def pages() -> list[tuple[str, str]]:
    labels = [json.loads(x) for x in (DATA / "hydration_labels.jsonl").open()]
    shells = [(x["url"], "shell") for x in labels if x["label"] == "shell"]
    complete = [x["url"] for x in labels if x["label"] == "complete"]
    random.Random(7).shuffle(complete)
    return shells + [(u, "complete") for u in complete[:67]]


def read() -> dict[str, dict]:
    out: dict[str, dict] = {}
    if OUT.exists():
        try:
            with gzip.open(OUT, "rt") as f:
                for line in f:
                    row = json.loads(line)
                    out[row["url"]] = row
        except (EOFError, OSError, json.JSONDecodeError):
            pass
    return out


async def record() -> None:
    todo = [(u, lab) for u, lab in pages() if u not in read()]
    print(f"{len(todo)} pages to record ({Settings().display})", flush=True)
    ladder = FetchLadder(Settings(judge_mode="heuristic"))
    gate = asyncio.Semaphore(Settings().browser_tabs)
    done = 0

    async def visit(url: str) -> dict:
        host = urlsplit(url).hostname or ""
        context = await ladder._context(host)
        t0 = time.monotonic()
        run = await context.open(url)
        page = run.page
        snaps: list[tuple[float, str, str]] = []  # (seconds, event, text)

        async def snap(event: str) -> None:
            try:
                text = await page.text()
            except ChromintError:
                return
            if not snaps or snaps[-1][2] != text or event != "poll":
                snaps.append((round(time.monotonic() - t0, 2), event, text))

        try:
            await snap("open")
            await _settle(page)
            await snap("settled")
            try:
                await page.evaluate("window.scrollTo(0, document.body.scrollHeight / 3)")
            except ChromintError:
                pass
            scrolled = time.monotonic()
            while time.monotonic() - scrolled < HORIZON:
                await asyncio.sleep(POLL)
                await snap("poll")
            await snap("end")
        finally:
            await run.finish(host)
        return {"snaps": snaps}

    async def one(url: str, label: str) -> None:
        nonlocal done
        async with gate:
            try:
                got = await asyncio.wait_for(visit(url), timeout=120)
            except (ChromintError, asyncio.TimeoutError) as exc:
                got = {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}
        with gzip.open(OUT, "at") as f:
            f.write(json.dumps({"url": url, "label": label, **got}) + "\n")
        done += 1
        if done % 20 == 0:
            print(f"{done}/{len(todo)}", flush=True)

    try:
        await asyncio.gather(*(one(u, lab) for u, lab in todo))
    finally:
        await ladder.aclose()


# ---- analyze ----------------------------------------------------------------


def words(text: str) -> int:
    return len(text.split())


def text_at(snaps: list, t: float) -> str:
    """The page's text at time `t` (the last snapshot at or before it)."""
    out = snaps[0][2]
    for s, _, text in snaps:
        if s > t:
            break
        out = text
    return out


def policies(snaps: list) -> dict[str, tuple[float, str]]:
    """(seconds, text) each policy would have read."""
    t_settled = next(s for s, e, _ in snaps if e == "settled")
    t_end = snaps[-1][0]
    out = {
        "open (minter settle 3 s)": (snaps[0][0], snaps[0][2]),
        "network quiet (today)": (t_settled, text_at(snaps, t_settled)),
        "quiet + scroll + 8 s": (min(t_settled + 8, t_end), text_at(snaps, t_settled + 8)),
    }
    for stable, cap in ((1.0, 8.0), (1.5, 8.0), (2.0, 10.0), (3.0, 12.0)):
        # after the scroll: read once the word count hasn't grown for
        # `stable` seconds (and the page has some text), or at the cap
        t = t_settled
        last_growth, best = t_settled, words(text_at(snaps, t_settled))
        while t < t_settled + cap and t < t_end:
            t += POLL
            n = words(text_at(snaps, t))
            if n > best * 1.02 + 5:
                best, last_growth = n, t
            if t - last_growth >= stable and best >= 30:
                break
        out[f"text still {stable:g} s (cap {cap:g} s)"] = (t, text_at(snaps, t))
    return out


def analyze() -> None:
    rows = [r for r in read().values() if "snaps" in r and any(e == "settled" for _, e, _ in r["snaps"])]
    failed = sum(1 for r in read().values() if "error" in r)
    print(f"{len(rows)} pages recorded ({failed} failed)")
    names = list(policies(rows[0]["snaps"]))
    for label in ("shell", "complete", None):
        sub = [r for r in rows if label is None or r["label"] == label]
        if not sub:
            continue
        print(f"\n== {label or 'all'}: {len(sub)} pages ==")
        print(f"{'policy':32} {'median s':>8} {'p90 s':>6}  {'share of final text':>19}  {'≥ 90% of it':>11}")
        for name in names:
            secs, shares = [], []
            for r in sub:
                final = r["snaps"][-1][2]
                t, text = policies(r["snaps"])[name]
                total, novel = coverage(text, final)
                secs.append(t)
                shares.append(1 - novel / total if total else 1.0)
            secs.sort()
            print(f"{name:32} {statistics.median(secs):8.1f} {secs[int(0.9 * (len(secs) - 1))]:6.1f}  "
                  f"{statistics.mean(shares):19.2f}  {sum(s >= 0.9 for s in shares):5}/{len(sub)}")


# ---- timeline: one visit, polled from the start ----------------------------

OUT2 = DATA / "waits_timeline.jsonl.gz"


def read2() -> dict[str, dict]:
    out: dict[str, dict] = {}
    if OUT2.exists():
        try:
            with gzip.open(OUT2, "rt") as f:
                for line in f:
                    row = json.loads(line)
                    out[row["url"]] = row
        except (EOFError, OSError, json.JSONDecodeError):
            pass
    return out


async def timeline() -> None:
    """Text every 0.5 s from when the page opens to 25 s, the time the
    network first went quiet (1 s, looked for in parallel), and one scroll
    at quiet or 6 s, whichever came first (the ladder's read)."""
    todo = [(u, lab) for u, lab in pages() if u not in read2()]
    print(f"{len(todo)} pages ({Settings().display})", flush=True)
    ladder = FetchLadder(Settings(judge_mode="heuristic"))
    gate = asyncio.Semaphore(Settings().browser_tabs)
    done = 0

    async def visit(url: str) -> dict:
        host = urlsplit(url).hostname or ""
        context = await ladder._context(host)
        run = await context.open(url)
        page = run.page
        t0 = time.monotonic()
        quiet: dict[str, float] = {}

        async def watch() -> None:
            try:
                await page.wait_for_network_idle(idle_ms=1_000, timeout_ms=25_000)
                quiet["t"] = time.monotonic() - t0
            except ChromintError:
                pass

        watcher = asyncio.create_task(watch())
        snaps: list[tuple[float, str]] = []
        scrolled = None
        try:
            while time.monotonic() - t0 < 25.0:
                now = time.monotonic() - t0
                if scrolled is None and ("t" in quiet or now >= 6.0):
                    try:
                        await page.evaluate("window.scrollTo(0, document.body.scrollHeight / 3)")
                    except ChromintError:
                        pass
                    scrolled = round(now, 2)
                try:
                    text = await page.text()
                    if not snaps or snaps[-1][1] != text:
                        snaps.append((round(time.monotonic() - t0, 2), text))
                except ChromintError:
                    pass
                await asyncio.sleep(POLL)
            snaps.append((round(time.monotonic() - t0, 2), snaps[-1][1] if snaps else ""))
        finally:
            watcher.cancel()
            await run.finish(host)
        return {"snaps": snaps, "quiet": quiet.get("t"), "scrolled": scrolled}

    async def one(url: str, label: str) -> None:
        nonlocal done
        async with gate:
            try:
                got = await asyncio.wait_for(visit(url), timeout=120)
            except (ChromintError, asyncio.TimeoutError) as exc:
                got = {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}
        with gzip.open(OUT2, "at") as f:
            f.write(json.dumps({"url": url, "label": label, **got}) + "\n")
        done += 1
        if done % 20 == 0:
            print(f"{done}/{len(todo)}", flush=True)

    try:
        await asyncio.gather(*(one(u, lab) for u, lab in todo))
    finally:
        await ladder.aclose()


def at(snaps: list, t: float) -> str:
    out = snaps[0][1]
    for s, text in snaps:
        if s > t:
            break
        out = text
    return out


def still_from(snaps: list, start: float, still: float, cap: float, floor: int = 30) -> float:
    """When a read that starts at `start` stops: text not grown for `still`
    seconds (and at least `floor` words), or `cap` seconds after `start`."""
    t, last, best = start, start, len(at(snaps, start).split())
    end = snaps[-1][0]
    while t < start + cap and t < end:
        t += POLL
        n = len(at(snaps, t).split())
        if n > best * 1.02 + 5:
            best, last = n, t
        if t - last >= still and best >= floor:
            break
    return t


def analyze2() -> None:
    rows = [r for r in read2().values() if r.get("snaps")]
    print(f"{len(rows)} pages, {sum('error' in r for r in read2().values())} failed; "
          f"never quiet in 25 s: {sum(r['quiet'] is None for r in rows)}")

    def policies2(r: dict) -> dict[str, float]:
        q = r["quiet"] if r["quiet"] is not None else 25.0
        sc = r["scrolled"] or 6.0
        return {
            "network quiet, cap 15 s (old)": min(q, 15.0),
            "quiet cap 15 s + still 2 s": still_from(r["snaps"], min(q, 15.0), 2.0, 10.0),
            "quiet cap 6 s + still 2 s (new)": still_from(r["snaps"], sc, 2.0, 10.0),
            "quiet cap 6 s + still 3 s": still_from(r["snaps"], sc, 3.0, 12.0),
            "quiet cap 6 s + still 2 s, ≥ 3 s": max(still_from(r["snaps"], sc, 2.0, 10.0), sc + 3.0),
            "fixed 15 s": 15.0,
        }

    names = list(policies2(rows[0]))
    for label in ("shell", "complete", None):
        sub = [r for r in rows if label is None or r["label"] == label]
        if not sub:
            continue
        print(f"\n== {label or 'all'}: {len(sub)} pages (after open; open itself took ~5 s) ==")
        print(f"{'policy':34} {'median s':>8} {'p90 s':>6}  {'share of 25 s text':>18}  {'≥ 90%':>7}")
        for name in names:
            secs, shares = [], []
            for r in sub:
                t = policies2(r)[name]
                total, novel = coverage(at(r["snaps"], t), r["snaps"][-1][1])
                secs.append(t)
                shares.append(1 - novel / total if total else 1.0)
            secs.sort()
            print(f"{name:34} {statistics.median(secs):8.1f} {secs[int(0.9 * (len(secs) - 1))]:6.1f}  "
                  f"{statistics.mean(shares):18.2f}  {sum(x >= 0.9 for x in shares):3}/{len(sub)}")


if __name__ == "__main__":
    step = sys.argv[1] if len(sys.argv) > 1 else ""
    if step == "record":
        asyncio.run(record())
    elif step == "analyze":
        analyze()
    elif step == "timeline":
        asyncio.run(timeline())
    elif step == "analyze-timeline":
        analyze2()
    else:
        print(__doc__)
