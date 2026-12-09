"""Extraction and matching eval on store pages.

    python eval/products.py            # label (cached), extract, score
    python eval/products.py --collect  # first: gather pages (eval/data/products/)

The page set depends on where you search from (Brave localizes to the IP).

Pages: the store pages gathered from Brave results for a few product
searches (eval/data/products/index.json + NNN.html.gz).

Labels: DeepSeek V4 Pro reads more of each page than the extractor does and
must quote the page for every value; a label whose quote isn't on the page
is dropped. They are proposals: every disagreement goes to
eval/data/products_review.csv, and eval/data/products_corrections.jsonl
({"id": N, "field": "price", "value": 89.99} or {"id": N, "same": "different"})
overrides them.

Scored per field and method: right, wrong (a different value: worse than
missing), missing. Methods: declared (JSON-LD/microdata/OpenGraph), model
(the grounded model alone), recipe (approved recipes, where one applies),
pipeline (what compare_product uses). Matching: the matcher's verdict vs
the label's "same product as the search?".
"""

from __future__ import annotations

import asyncio
import csv
import gzip
import json
import os
import re
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

from chromint_llamaindex import llm_extract
from chromint_llamaindex.compare import NOT_STORES, Identity, model_tokens
from chromint_llamaindex.config import Settings
from chromint_llamaindex.ladder import FetchLadder
from chromint_llamaindex.sites.brave import BraveSearch
from chromint_llamaindex.extract import structured
from chromint_llamaindex.product import Product
from chromint_llamaindex.productpage import read_product
from chromint_llamaindex.recipes import Recipes, same
from chromint_llamaindex.same import DIFFERENT, SAME
from chromint_llamaindex.same import decide as same_decide

DATA = Path(__file__).parent / "data"
PAGES = DATA / "products"
LABEL_MODEL = os.environ.get("LABEL_MODEL", "deepseek-v4-pro")
FIELDS = ("name", "brand", "price", "currency", "stock", "condition", "rating", "rating_count")

RUBRIC = """\
You label a store web page for an evaluation of product extraction. The
visitor searched for: "{query}".

Report what the page itself shows about the ONE product it is the page for,
copying each value's evidence verbatim from the page text. If the page isn't
a single product's page (a search/category listing, an article, a help
page), say so and give no fields.

JSON:
{{"page_type": "product" | "listing" | "article" | "other",
 "name": {{"value": str, "quote": str}} | null,
 "brand": {{"value": str, "quote": str}} | null,
 "price": {{"value": number, "quote": str}} | null,   // the price a buyer pays now for this product's main offer
 "currency": "<ISO code>" | null,
 "stock": {{"value": "in_stock"|"out_of_stock"|"preorder"|"backorder", "quote": str}} | null,
 "condition": {{"value": "new"|"used"|"refurbished"|"open_box", "quote": str}} | null,
 "rating": {{"value": number, "quote": str}} | null,        // average stars out of 5
 "rating_count": {{"value": integer, "quote": str}} | null,  // number of ratings or reviews, "4.5K" = 4500
 "same": "same" | "different_model" | "different_edition" | "accessory_or_bundle" | "unclear",
 "same_why": str}}

"same": is this page's product the product the visitor searched for? Same
product in another colour or size counts as "same". A newer/older
generation, Pro/Ultra/Mini edition, or another model is "different_model" or
"different_edition". Use null when the page doesn't show a value; never guess.
"""


def view(page: str) -> str:
    return llm_extract.visible_text(page)[:30_000]


async def label(client: httpx.AsyncClient, row: dict, page: str) -> dict:
    query = re.sub(r"\s+price$", "", row["query"])
    text = view(page)
    for attempt in range(4):
        try:
            r = await client.post("https://api.deepseek.com/chat/completions", json={
                "model": LABEL_MODEL, "temperature": 0, "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": RUBRIC.format(query=query)},
                             {"role": "user", "content": f"URL: {row['final_url']}\n\nPage text:\n{text}"}]})  # fmt: skip
            r.raise_for_status()
            out = json.loads(r.json()["choices"][0]["message"]["content"])
            break
        except (httpx.HTTPError, ValueError, KeyError):
            await asyncio.sleep(3 * (attempt + 1))
    else:
        return {"id": row["id"], "failed": True}
    # Keep a value only if its quote is on the page (the labeler's grounding).
    norm = " ".join(text.lower().split())
    fields = {}
    for f in FIELDS:
        v = out.get(f)
        if f == "currency":
            fields[f] = v if isinstance(v, str) and re.fullmatch(r"[A-Z]{3}", v) else None
        elif isinstance(v, dict) and v.get("value") not in (None, ""):
            quote = " ".join(str(v.get("quote", "")).lower().split())
            fields[f] = v["value"] if quote and quote[:60] in norm else None
        else:
            fields[f] = None
    return {"id": row["id"], "query": query, "page_type": out.get("page_type"), "fields": fields,
            "same": out.get("same"), "same_why": out.get("same_why")}  # fmt: skip


def as_value(field: str, v):
    if v is None:
        return None
    if field in ("price", "rating"):
        try:
            return float(str(v).replace(",", "").lstrip("$"))
        except ValueError:
            return None
    if field == "rating_count":
        try:
            return int(float(str(v).replace(",", "")))
        except ValueError:
            return None
    return v


def score(field: str, truth, got) -> str:
    truth, got = as_value(field, truth), as_value(field, got)
    if truth is None:
        return "n/a" if got is None else "extra"
    if got is None:
        return "missing"
    if field in ("name",):  # names: most words agree
        tw, gw = set(re.findall(r"[a-z0-9]+", str(truth).lower())), set(re.findall(r"[a-z0-9]+", str(got).lower()))
        return "right" if tw and len(tw & gw) / len(tw) >= 0.7 else "wrong"
    if field == "rating_count":  # "44.5K" on the page vs 44,571 in the data: the same count
        return "right" if abs(truth - got) <= max(1, 0.012 * truth) else "wrong"
    return "right" if same(field, truth, got) else "wrong"


async def main() -> None:
    load_dotenv(".env")
    index = [r for r in json.load(open(PAGES / "index.json")) if r["ok"] and (PAGES / f"{r['id']:03d}.html.gz").exists()]
    pages = {r["id"]: gzip.open(PAGES / f"{r['id']:03d}.html.gz", "rt").read() for r in index}
    labels_path = DATA / "products_labels.jsonl"
    labels = {x["id"]: x for x in map(json.loads, labels_path.open())} if labels_path.exists() else {}
    key = os.environ["DEEPSEEK_API_KEY"]
    async with httpx.AsyncClient(headers={"Authorization": f"Bearer {key}"}, timeout=180) as client:
        gate = asyncio.Semaphore(5)

        async def lab(r: dict) -> None:
            async with gate:
                x = await label(client, r, pages[r["id"]])
            labels[r["id"]] = x
            with labels_path.open("a") as f:
                f.write(json.dumps(x) + "\n")

        todo = [r for r in index if r["id"] not in labels]
        if todo:
            print(f"labeling {len(todo)} pages with {LABEL_MODEL} ...", flush=True)
            await asyncio.gather(*(lab(r) for r in todo))

        # Human corrections override.
        corr_path = DATA / "products_corrections.jsonl"
        if corr_path.exists():
            for c in map(json.loads, corr_path.open()):
                x = labels[c["id"]]
                if "field" in c:
                    x["fields"][c["field"]] = c["value"]
                if "same" in c:
                    x["same"] = c["same"]
                if "page_type" in c:
                    x["page_type"] = c["page_type"]
                x["human"] = True

        # Extract every page every way (model reads cached).
        cache_path = DATA / "products_extracted.jsonl"
        cache = {x["id"]: x for x in map(json.loads, cache_path.open())} if cache_path.exists() else {}
        approved = Recipes()

        async def ext(r: dict) -> None:
            if r["id"] in cache:
                return
            page, url = pages[r["id"]], r["final_url"]
            declared = structured(page, url)
            async with gate:
                got = await llm_extract.extract(page, url, client)
                kind, piped, notes = await read_product(url, page, recipes=approved, llm=client)
            recipe = approved.for_url(url)
            out = {
                "id": r["id"],
                "declared": declared.to_dict() if declared else None,
                "model": got[1].to_dict() if got else None, "model_page_type": got[0] if got else None,
                "recipe": recipe.apply(page, url).to_dict() if recipe else None,
                "pipeline": piped.to_dict() if piped else None, "pipeline_page_type": kind,
                "asked_model": notes["asked_model"],
            }  # fmt: skip
            cache[r["id"]] = out
            with cache_path.open("a") as f:
                f.write(json.dumps(out) + "\n")

        missing = [r for r in index if r["id"] not in cache]
        if missing:
            print(f"extracting {len(missing)} pages ...", flush=True)
            await asyncio.gather(*(ext(r) for r in missing))

    rows = [(r, labels[r["id"]], cache[r["id"]]) for r in index if not labels[r["id"]].get("failed")]
    products = [(r, l, c) for r, l, c in rows if l.get("page_type") == "product"]
    print(f"\n{len(rows)} pages labeled: {sum(1 for _, l, _ in rows if l.get('page_type') == 'product')} product pages, "
          f"{sum(1 for _, l, _ in rows if l.get('page_type') != 'product')} other; "
          f"{sum(1 for _, l, _ in rows if l.get('human'))} human-checked")  # fmt: skip

    # Page type: does the pipeline call a product page a product page?
    pt = [(l.get("page_type") == "product", c["pipeline_page_type"] == "product") for _, l, c in rows]
    tp = sum(a and b for a, b in pt)
    print(f"product page detection: {tp}/{sum(a for a, _ in pt)} found, "
          f"{sum(b and not a for a, b in pt)} non-product pages taken for products")  # fmt: skip

    print("\n== fields on product pages: right / wrong / missing (of pages that show the field) ==")
    methods = ("declared", "model", "pipeline")
    print(f"{'field':13}" + "".join(f"{m:>24}" for m in methods))
    review = []
    for f in FIELDS:
        cells = []
        for m in methods:
            counts = {"right": 0, "wrong": 0, "missing": 0}
            for r, l, c in products:
                rec = c.get(m) or {}
                s = score(f, l["fields"].get(f), rec.get(f))
                if s in counts:
                    counts[s] += 1
                if m == "pipeline" and s == "wrong":
                    review.append((r, l, f, l["fields"].get(f), rec.get(f), (rec.get("sources") or {}).get(f)))
            n = sum(counts.values())
            cells.append(f"{counts['right']:>3}/{counts['wrong']:>2}/{counts['missing']:>2} of {n:<3}" if n else "-")
        print(f"{f:13}" + "".join(f"{x:>24}" for x in cells))

    # Recipes, where one applies.
    rec_rows = [(r, l, c) for r, l, c in products if c.get("recipe")]
    if rec_rows:
        print(f"\nrecipe pages ({len(rec_rows)}):", ", ".join(
            f"{f} {sum(score(f, l['fields'].get(f), c['recipe'].get(f)) == 'right' for _, l, c in rec_rows)}/"
            f"{sum(l['fields'].get(f) is not None for _, l, c in rec_rows)}" for f in ("name", "price", "rating", "rating_count")))  # fmt: skip
    asked = sum(c["asked_model"] for _, _, c in rows)
    print(f"pipeline asked the model on {asked}/{len(rows)} pages")

    # Matching.
    print("\n== matching: matcher verdict vs label ==")
    table: dict[tuple[str, str], int] = {}
    for r, l, c in products:
        rec = c.get("pipeline")
        if not rec or not l.get("same"):
            continue
        p = Product.from_dict(rec)
        verdict, why = Identity(l["query"], models=model_tokens(l["query"])).match(p)
        truth = "same" if l["same"] == "same" else ("unclear" if l["same"] == "unclear" else "not same")
        table[(truth, verdict)] = table.get((truth, verdict), 0) + 1
        bad = (truth == "not same" and verdict in ("exact", "likely")) or (truth == "same" and verdict == "different")
        if bad:
            review.append((r, l, "same", l["same"], f"{verdict} ({why})", "matcher"))
    verdicts = ("exact", "likely", "unsure", "different")
    print(f"{'label':10}" + "".join(f"{v:>11}" for v in verdicts))
    for truth in ("same", "not same", "unclear"):
        print(f"{truth:10}" + "".join(f"{table.get((truth, v), 0):>11}" for v in verdicts))

    # The decision model on the rules' unsure matches (answers cached).
    settings = Settings()
    if settings.codiv_api_key:
        dpath = DATA / "products_decider.jsonl"
        dcache = {x["id"]: x for x in map(json.loads, dpath.open())} if dpath.exists() else {}
        unsure = []
        for r, l, c in products:
            if not c.get("pipeline") or not l.get("same"):
                continue
            p = Product.from_dict(c["pipeline"])
            v, why = Identity(l["query"], models=model_tokens(l["query"])).match(p)
            if v == "unsure":
                unsure.append((r, l, p, why))
        async with httpx.AsyncClient(timeout=settings.decider_timeout) as http:
            for r, l, p, why in unsure:
                if r["id"] not in dcache:
                    d = await same_decide(l["query"], p, settings, http)
                    dcache[r["id"]] = {"id": r["id"], "p": d.p_same, "relation": d.relation}
                    with dpath.open("a") as f:
                        f.write(json.dumps(dcache[r["id"]]) + "\n")
        for r, l, p, why in unsure:  # the verdict rule, applied to the cached answers
            c = dcache[r["id"]]
            c["verdict"] = ("likely" if c["p"] >= SAME and c["relation"] == "same" and not why.startswith("name adds")
                            else "different" if c["p"] <= DIFFERENT and c["relation"] != "same" else "unsure")  # fmt: skip
        print(f"\nthe decision model on the {len(unsure)} unsure matches:")
        dt: dict[tuple[str, str], int] = {}
        for r, l, p, _ in unsure:
            truth = "same" if l["same"] == "same" else "not same"
            dt[(truth, dcache[r["id"]]["verdict"])] = dt.get((truth, dcache[r["id"]]["verdict"]), 0) + 1
            if (truth == "same") != (dcache[r["id"]]["verdict"] == "likely") and dcache[r["id"]]["verdict"] != "unsure":
                review.append((r, l, "same", l["same"], f"decider {dcache[r['id']]['verdict']} "
                               f"({dcache[r['id']]['relation']}, {dcache[r['id']]['p']:.2f})", "decider"))  # fmt: skip
        print(f"{'label':10}" + "".join(f"{v:>11}" for v in ("likely", "unsure", "different")))
        for truth in ("same", "not same"):
            print(f"{truth:10}" + "".join(f"{dt.get((truth, v), 0):>11}" for v in ("likely", "unsure", "different")))
        for r, l, p, _ in unsure:
            truth = "same" if l["same"] == "same" else "not same"
            v = dcache[r["id"]]["verdict"]
            table[(truth, "unsure")] -= 1
            table[(truth, v)] = table.get((truth, v), 0) + 1
        print("rules + decision model:")
        print(f"{'label':10}" + "".join(f"{v:>11}" for v in verdicts))
    for truth in ("same", "not same", "unclear"):
        print(f"{truth:10}" + "".join(f"{table.get((truth, v), 0):>11}" for v in verdicts))
    passed = sum(table.get(("not same", v), 0) for v in ("exact", "likely"))
    kept = sum(table.get(("same", v), 0) for v in ("exact", "likely"))
    print(f"wrong products let through as matches: {passed}; same products accepted: {kept}/"
          f"{sum(table.get(('same', v), 0) for v in verdicts)}")  # fmt: skip

    with (DATA / "products_review.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "url", "field", "label", "extracted", "source", "label_note"])
        for r, l, field, truth, got, src in review:
            w.writerow([r["id"], r["final_url"], field, truth, got, src, l.get("same_why") if field == "same" else ""])
    print(f"\n{len(review)} disagreements to review in eval/data/products_review.csv")


QUERIES = ["sony wh-1000xm5", "sony wh-1000xm5 price", "bose quietcomfort ultra headphones price",
           "apple airpods pro 2 price", "logitech mx master 3s price", "kindle paperwhite price",
           "nintendo switch oled price", "dyson v15 detect price", "instant pot duo 7-in-1 price"]  # fmt: skip


async def collect() -> None:
    """Brave results for QUERIES, minus non-stores; each fetched once over
    HTTP (no browser) and stored with an index."""
    search = BraveSearch()
    urls: dict[str, dict] = {}
    for q in QUERIES:
        page = await search.search(q)
        for r in page.results:
            host = r.host or ""
            if r.url and not NOT_STORES.search(host) and r.subtype in ("product", "generic", None):
                urls.setdefault(r.url, {"query": q, "position": r.position, "site": r.site})
        await asyncio.sleep(1.2)
    PAGES.mkdir(parents=True, exist_ok=True)
    ladder = FetchLadder(Settings(judge_mode="heuristic"))
    ladder.browser_budget = 0
    index = []

    async def one(i: int, u: str) -> None:
        f = await ladder.fetch(u)
        index.append({"id": i, "url": u, **urls[u], "status": f.status, "ok": f.ok, "final_url": f.final_url,
                      "kind": f.verdict.page_kind if f.verdict else None})  # fmt: skip
        if f.ok:
            with gzip.open(PAGES / f"{i:03d}.html.gz", "wt") as fh:
                fh.write(f.html)

    await asyncio.gather(*(one(i, u) for i, u in enumerate(urls)))
    await ladder.aclose()
    json.dump(sorted(index, key=lambda r: r["id"]), open(PAGES / "index.json", "w"), indent=1)
    print(f"{sum(r['ok'] for r in index)}/{len(index)} pages read")


if __name__ == "__main__":
    asyncio.run(collect() if "--collect" in sys.argv else main())
