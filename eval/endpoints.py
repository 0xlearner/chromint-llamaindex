"""Can a shell's content be read from the page's own data request?

For the pages `eval/hydration.py` labels as shells (the browser shows
content their HTTP response lacks), this records the page's XHR/fetch
responses in the browser and asks three questions:

1. Coverage: does one JSON response carry the text HTTP lacked? Measured
   as the share of the browser's text covered by the HTTP text plus the
   response's strings (five-word runs as in rendermemory.coverage, and a
   lenient bag-of-words figure beside it).
2. Prediction: for two pages of a template, does every part of the
   endpoint's URL and body that differs come from the page's URL or its
   HTTP HTML? Then a later page's endpoint can be built without a browser.
3. Replay: does the endpoint answer plain HTTP (chromint's client, Chrome's
   identity, no cookies), with the same content?

    python eval/endpoints.py capture    # browser, ~133 pages (resumable)
    python eval/endpoints.py analyze

Data: eval/data/endpoints.jsonl.gz (not committed: third-party data).
"""
from __future__ import annotations

import asyncio
import gzip
import json
import re
import sys
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

sys.path.insert(0, str(Path(__file__).parent))

from chromint import ChromintError  # noqa: E402
from chromint.http import Client  # noqa: E402

from chromint_llamaindex.config import Settings  # noqa: E402
from chromint_llamaindex.ladder import FetchLadder, _settle  # noqa: E402
from chromint_llamaindex.rendermemory import _words, coverage, template_key  # noqa: E402
from hydration import DATA, read_rows  # noqa: E402

OUT = DATA / "endpoints.jsonl.gz"
#: Responses worth keeping: JSON, or text that parses as JSON (GraphQL,
#: Next's flight data is not JSON and is left out).
JSONISH = re.compile(r"json|javascript|text/plain", re.I)
#: Requests that never carry the page's content.
NOISE = re.compile(
    r"google-analytics|googletagmanager|doubleclick|facebook\.|segment\.|sentry|"
    r"datadog|newrelic|nr-data|optimizely|hotjar|clarity\.ms|onetrust|cookielaw|"
    r"/collect\b|/beacon|/log\b|/logs\b|/track|/telemetry|/metrics|/events?\b|"
    r"amplitude|mixpanel|braze|branch\.io|adsystem|adservice|prebid|criteo|"
    r"recaptcha|hcaptcha|turnstile|/rum\b|/gtag/",
    re.I,
)


def shells() -> list[str]:
    labels = [json.loads(x) for x in (DATA / "hydration_labels.jsonl").open()]
    return [x["url"] for x in labels if x["label"] == "shell"]


def read_captures() -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not OUT.exists():
        return out
    try:
        with gzip.open(OUT, "rt") as f:
            for line in f:
                row = json.loads(line)
                out[row["url"]] = row
    except (EOFError, OSError, json.JSONDecodeError):
        pass  # an interrupted run's last member
    return out


# ---- capture ----------------------------------------------------------------


async def capture() -> None:
    todo = [u for u in shells() if u not in read_captures()]
    print(f"{len(todo)} pages to capture", flush=True)
    ladder = FetchLadder(Settings(judge_mode="heuristic"))
    gate = asyncio.Semaphore(Settings().browser_tabs)
    done = 0

    async def visit(url: str) -> dict:
        host = urlsplit(url).hostname or ""
        context = await ladder._context(host)
        run = await context.open(url)
        page = run.page
        try:
            # Capture starts once the page is past its challenges (it turns
            # on CDP's Network domain); the reload re-sends the data requests.
            async with page.capture(resource_types=("XHR", "Fetch"), max_body=4 << 20,
                                    max_requests=300) as cap:
                await page.reload()
                await _settle(page)
                await asyncio.sleep(6)  # lazy parts
                exchanges = await cap.exchanges()
            text = await page.text()
        finally:
            await run.finish(host)
        kept = []
        for e in exchanges:
            body = e.text() or ""
            if e.status is None or NOISE.search(e.url) or not body.strip():
                continue
            if not JSONISH.search(e.mime_type or "") and body.lstrip()[:1] not in "{[":
                continue
            try:
                json.loads(body)
            except ValueError:
                continue
            kept.append({
                "url": e.url, "method": e.method, "status": e.status, "mime": e.mime_type,
                "request_headers": e.request_headers, "request_body": e.request_body,
                "truncated": e.truncated, "body": body,
            })
        return {"exchanges": kept, "seen": len(exchanges), "browser_text": text}

    async def one(url: str) -> None:
        nonlocal done
        async with gate:
            try:
                got = await asyncio.wait_for(visit(url), timeout=90)
            except (ChromintError, asyncio.TimeoutError) as exc:
                got = {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}
        with gzip.open(OUT, "at") as f:
            f.write(json.dumps({"url": url, **got}) + "\n")
        done += 1
        if done % 10 == 0:
            print(f"{done}/{len(todo)}", flush=True)

    try:
        await asyncio.gather(*(one(u) for u in todo))
    finally:
        await ladder.aclose()


# ---- analyze ----------------------------------------------------------------

_SKIP_KEYS = re.compile(r"^(?:__typename|id|_id|uuid|key|slug|url|href|src|image|img|icon|"
                        r"class(?:name)?|style|color|width|height|type|token|hash|cursor)$", re.I)


def json_text(value, key: str = "") -> list[str]:
    """The strings and numbers a page could show, in document order: one
    line per object, its scalar values joined."""
    lines: list[str] = []

    def walk(v, k: str) -> None:
        if isinstance(v, dict):
            row = []
            for kk, vv in v.items():
                if isinstance(vv, (dict, list)):
                    continue
                if _SKIP_KEYS.match(kk) or vv is None or isinstance(vv, bool):
                    continue
                s = str(vv)
                if s.startswith(("http://", "https://", "/")) or len(s) > 5000:
                    continue
                row.append(s)
            if row:
                lines.append(" ".join(row))
            for kk, vv in v.items():
                if isinstance(vv, (dict, list)):
                    walk(vv, kk)
        elif isinstance(v, list):
            scalars = [str(x) for x in v if isinstance(x, (str, int, float)) and not isinstance(x, bool)]
            if scalars:
                lines.append(" ".join(scalars))
            for x in v:
                if isinstance(x, (dict, list)):
                    walk(x, k)
        elif isinstance(v, str) and v.strip()[:1] in "{[":
            try:
                walk(json.loads(v), k)  # JSON inside a string (GraphQL, BFFs)
            except ValueError:
                pass

    walk(value, key)
    return lines


def bag_cover(http_md: str, extra: str, browser_md: str) -> float:
    """Share of the browser's words HTTP lacked that `extra` has (any order)."""
    have = set(_words(http_md))
    novel = [w for w in _words(browser_md) if w not in have]
    if not novel:
        return 1.0
    extra_words = set(_words(extra))
    return sum(w in extra_words for w in novel) / len(novel)


def parts(url: str, body: str | None) -> dict[str, str]:
    """An endpoint's variable-looking parts: path segments, query values,
    and scalar values in a JSON body."""
    s = urlsplit(url)
    out = {f"host": s.hostname or ""}
    for i, seg in enumerate(s.path.split("/")):
        out[f"p{i}"] = unquote(seg)
    for k, v in parse_qsl(s.query, keep_blank_values=True):
        out[f"q:{k}"] = v
    if body:
        try:
            def flat(v, prefix):
                if isinstance(v, dict):
                    for k, x in v.items():
                        flat(x, f"{prefix}.{k}")
                elif isinstance(v, list):
                    for i, x in enumerate(v[:20]):
                        flat(x, f"{prefix}[{i}]")
                elif v is not None:
                    out[f"b{prefix}"] = str(v)
            flat(json.loads(body), "")
        except ValueError:
            for k, v in parse_qsl(body, keep_blank_values=True):
                out[f"f:{k}"] = v
    return out


def best_exchange(row: dict, http_md: str, browser_md: str) -> tuple[dict | None, int, list]:
    """The response that covers most of the browser text HTTP lacked."""
    total, base_novel = coverage(http_md, browser_md)
    best, best_novel, scored = None, base_novel, []
    for e in row.get("exchanges", []):
        if not 200 <= e["status"] < 300:
            continue
        text = "\n".join(json_text(json.loads(e["body"])))
        _, novel = coverage(http_md + "\n" + text, browser_md)
        scored.append((base_novel - novel, e))
        if novel < best_novel:
            best, best_novel = e, novel
    scored.sort(key=lambda t: -t[0])
    return best, best_novel, scored


async def analyze() -> None:
    rows = read_rows()
    caps = read_captures()
    client = Client(chrome="latest", os=Settings().os, timeout=20, max_body=8 << 20)
    results = []
    for url in shells():
        cap = caps.get(url)
        if cap is None or "error" in cap:
            results.append({"url": url, "state": "capture failed" if cap else "not captured"})
            continue
        http_md = rows[url]["http"]["markdown"]
        browser_md = rows[url]["browser"]["markdown"]
        total, base_novel = coverage(http_md, browser_md)
        all_text = "\n".join("\n".join(json_text(json.loads(e["body"])))
                             for e in cap["exchanges"] if 200 <= e["status"] < 300)
        _, all_novel = coverage(http_md + "\n" + all_text, browser_md)
        best, best_novel, _ = best_exchange(cap, http_md, browser_md)
        r = {
            "url": url, "split": rows[url]["split"], "template": template_key(url),
            "words": total, "novel_http": base_novel, "novel_best": best_novel,
            "novel_all": all_novel, "bag_all": bag_cover(http_md, all_text, browser_md),
            "n_json": len(cap["exchanges"]), "best": best and best["url"],
            "best_method": best and best["method"],
        }
        if best is not None:
            r["best_parts"] = parts(best["url"], best.get("request_body"))
            r["page_url"] = url
            r["html"] = rows[url]["http"]["html"]
            # replay over plain HTTP: Chrome's identity, no cookies, the
            # request's own non-cookie headers
            headers = [(k, v) for k, v in best["request_headers"]
                       if k.lower() not in ("cookie", "host", "content-length")
                       and not k.startswith(":")]
            try:
                resp = await client.request(best["method"], best["url"], kind="fetch",
                                            headers=headers, content=best.get("request_body"))
                body = resp.text()
                r["replay_status"] = resp.status
                try:
                    text = "\n".join(json_text(json.loads(body)))
                    _, n = coverage(http_md + "\n" + text, browser_md)
                    r["replay_novel"] = n
                except ValueError:
                    r["replay_novel"] = None
            except ChromintError as exc:
                r["replay_status"] = f"error {type(exc).__name__}"
            r["auth_headers"] = sorted({k.lower() for k, _ in best["request_headers"]
                                        if re.search(r"auth|token|key|csrf|signature|x-",
                                                     k, re.I)})
        results.append(r)

    # prediction: siblings of a template, both with a best endpoint
    by_template: dict[str, list[dict]] = {}
    for r in results:
        if r.get("best"):
            by_template.setdefault(r["template"], []).append(r)
    for group in by_template.values():
        if len(group) < 2:
            continue
        for r in group:
            other = next(g for g in group if g is not r)
            a, b = r["best_parts"], other["best_parts"]
            if set(a) != set(b):
                r["predictable"] = "different shape"
                continue
            diff = {k: v for k, v in a.items() if b.get(k) != v}
            sources = unquote(r["page_url"]) + "\n" + r["html"]
            missing = {k: v for k, v in diff.items() if v not in sources}
            r["predictable"] = "yes" if not missing else ("from URL" if all(
                v in unquote(r["page_url"]) for v in diff.values()) else "no")
            r["unexplained"] = missing
    for r in results:
        r.pop("html", None)
        r.pop("best_parts", None)

    out = DATA / "endpoints_report.jsonl"
    with out.open("w") as f:
        for r in results:
            f.write(json.dumps(r) + "\n")
    report(results)


def report(results: list[dict]) -> None:
    for split in ("dev", "test", None):
        sub = [r for r in results if split is None or r.get("split") == split]
        ok = [r for r in sub if "words" in r]
        name = split or "all"
        n = len(sub)
        print(f"\n== {name}: {n} shells, {len(ok)} captured ==")

        def share(cond) -> str:
            k = sum(1 for r in ok if cond(r))
            return f"{k}/{len(ok)}"

        covered = lambda novel_key: (lambda r: r[novel_key] < 75 or r[novel_key] < 0.25 * r["words"])  # noqa: E731
        print("covered by HTTP alone            ", share(covered("novel_http")))
        print("covered by HTTP + best response  ", share(covered("novel_best")))
        print("covered by HTTP + all responses  ", share(covered("novel_all")))
        print("novel words found anywhere in JSON (bag) ≥ 75%", share(lambda r: r["bag_all"] >= 0.75))
        best_ok = [r for r in ok if r.get("best") and covered("novel_best")(r)]
        print(f"of the {len(best_ok)} covered by one response:")
        print("   GET                            ", sum(r["best_method"] == "GET" for r in best_ok))
        print("   replays over plain HTTP, 2xx   ",
              sum(isinstance(r.get("replay_status"), int) and 200 <= r["replay_status"] < 300 for r in best_ok))
        print("   replay still covers the text   ",
              sum(r.get("replay_novel") is not None and covered("replay_novel")(r) for r in best_ok))
        print("   sends auth/token-like headers  ", sum(bool(r.get("auth_headers")) for r in best_ok))
        pred = [r for r in best_ok if "predictable" in r]
        print(f"   with a sibling to compare: {len(pred)}; endpoint predictable from page "
              f"URL+HTML: {sum(r['predictable'] in ('yes', 'from URL') for r in pred)} "
              f"(from the URL alone: {sum(r['predictable'] == 'from URL' for r in pred)})")
    print()
    for r in results:
        if "words" not in r:
            print(f"  {r['state']:14} {r['url'][:90]}")
            continue
        print(f"  {r['split']:4} novel {r['novel_http']:5} → best {r['novel_best']:5} / all "
              f"{r['novel_all']:5} of {r['words']:5}  bag {r['bag_all']:.2f}  "
              f"{r.get('best_method') or '':4} {r.get('replay_status', '')!s:6} "
              f"{r.get('predictable', ''):15} {r['url'][:60]}  ← {str(r.get('best'))[:70]}")


if __name__ == "__main__":
    step = sys.argv[1] if len(sys.argv) > 1 else ""
    if step == "capture":
        asyncio.run(capture())
    elif step == "analyze":
        asyncio.run(analyze())
    else:
        print(__doc__)
