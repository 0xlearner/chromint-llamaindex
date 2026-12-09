"""The last extraction step: a model reads the page text and fills what
structured data left empty, and says what kind of page it is.

Grounding: every value it returns must be found in the page's visible text
(prices and counts in any usual format, names by most of their words,
quotes verbatim). Anything not found is dropped, and the record says which
fields a model supplied.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

import httpx
from lxml import html as lxml_html

from . import stock
from .product import FIELDS, Product

MODEL = os.environ.get("EXTRACT_MODEL", "deepseek-flash")
PAGE_TYPES = ("product", "listing", "article", "other")
MAX_TEXT = 14_000

PROMPT = """\
You read one web page's visible text and extract facts about the product it
sells. Copy values exactly as the page shows them; never infer, convert or
guess. Use null for anything the page doesn't show. Answer as JSON:

{"page_type": "product" | "listing" | "article" | "other",
 "name": str, "brand": str, "model": str, "gtin": str, "mpn": str, "sku": str,
 "price": "<the price as printed, e.g. $1,299.99>", "currency": "<ISO code>",
 "list_price": "<the was/list price as printed>",
 "stock_text": "<the page's exact stock wording, e.g. 'Only 3 left'>",
 "condition_text": "<the page's exact condition wording, e.g. 'Refurbished'>",
 "color": "<the selected colour as shown>", "size": "<the selected size as shown>",
 "capacity": "<the selected storage/volume as shown, e.g. 256GB, 6 Quart>",
 "seller": "<who sells the main offer, e.g. 'Sold by X'>", "shipping": "<exact shipping wording>",
 "other_offers": "<the page's line about other sellers' offers, e.g. 'New & Used (35) from $197.99'>",
 "rating": "<e.g. 4.6>", "rating_count": "<e.g. 1,234>",
 "stars": {"5": "<share or count of 5-star ratings as printed>", "4": ..., "3": ..., "2": ..., "1": ...},
 "features": [up to 8 short feature lines copied from the page],
 "specs": {spec name: value, up to 15},
 "review_snippets": [up to 3 short customer-review sentences copied verbatim]}

page_type: "product" = one product's own page (with price or buy button);
"listing" = search results, a category, or several products; "article" =
a review, news or blog post; "other" = anything else. For a listing or
article, give only page_type and leave the rest null.
"""


def visible_text(page: str) -> str:
    try:
        root = lxml_html.document_fromstring(page) if page.strip() else None
    except Exception:
        return ""
    if root is None:
        return ""
    for junk in root.xpath("//script|//style|//noscript|//svg|//template|//head"):
        junk.drop_tree()
    main = root.xpath("//main") or root.xpath("//body") or [root]
    # A space between elements: text_content() glues "Read more" and "Out of
    # stock" into "Read moreOut of stock", and "$56.72" and "1 each" into
    # "$56.721 each".
    return " ".join(" ".join(main[0].itertext()).split())


# ---- grounding ------------------------------------------------------------


def _norm(text: str) -> str:
    """Lowercase words and numbers; a period survives only inside a number."""
    text = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", text.lower())
    return re.sub(r"[^a-z0-9.]+", " ", text).strip()


def _number(text: Any) -> float | None:
    m = re.search(r"\d[\d,]*(?:\.\d+)?", str(text or ""))
    return float(m.group(0).replace(",", "")) if m else None


def _count(text: Any) -> float | None:
    """'12.3K' -> 12300, '1,234 ratings' -> 1234."""
    if m := re.search(r"(\d+(?:\.\d+)?)\s?[kK]\b", str(text or "")):
        return round(float(m.group(1)) * 1000)
    return _number(text)


def _number_on_page(value: float, page: str) -> bool:
    """True if the page prints `value`: 1299.99 as 1,299.99 / 1299.99 / 1.299,99;
    1299 also as 1,299 or 1299.00; 4.6 as 4.6; 12000 also as 12K."""
    found = {float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", page)}
    found |= {float(a.replace(".", "") + "." + b) for a, b in re.findall(r"(\d{1,3}(?:\.\d{3})+),(\d{2})\b", page)}
    found |= {round(float(x) * 1000) for x in re.findall(r"(\d+(?:\.\d+)?)\s?[kK]\b", page)}
    return any(abs(value - f) < 0.005 for f in found)


def _words_on_page(value: str, page_norm: str, share: float = 0.7) -> bool:
    words = [w for w in _norm(value).split() if len(w) > 1]
    if not words:
        return False
    hits = sum(1 for w in words if f" {w} " in f" {page_norm} ")
    return hits / len(words) >= share


def _exact_on_page(value: str, page_norm: str) -> bool:
    v = _norm(value)
    return bool(v) and f" {v} " in f" {page_norm} "


def ground(raw: dict[str, Any], page: str, url: str) -> tuple[str, Product]:
    """Keep only what the page shows. Returns (page_type, product)."""
    page_type = raw.get("page_type") if raw.get("page_type") in PAGE_TYPES else "other"
    norm = _norm(page)
    p = Product(url=url)

    def text(name: str, exact: bool = False) -> str | None:
        v = raw.get(name)
        if not isinstance(v, str) or not v.strip():
            return None
        return v.strip() if (_exact_on_page(v, norm) if exact else _words_on_page(v, norm)) else None

    p.name, p.brand, p.seller, p.shipping = text("name"), text("brand", True), text("seller"), text("shipping")
    p.color, p.size, p.capacity = text("color"), text("size"), text("capacity")
    if (other := text("other_offers")) is not None:
        nums = re.findall(r"\d[\d,]*(?:\.\d+)?", other)
        count = re.search(r"\((\d+)\)|(\d+)\s+(?:more |other )?(?:sellers|offers|options)", other, re.I)
        price = re.search(r"\$\s?([\d,]+(?:\.\d+)?)|(?:from|starting at)\s+[^\d]{0,4}([\d,]+(?:\.\d+)?)", other, re.I)
        if price:
            p.best_offer_price = float((price.group(1) or price.group(2)).replace(",", ""))
        if count:
            p.offer_count = int(count.group(1) or count.group(2))
        if nums and re.search(r"used|pre-owned|refurb", other, re.I):
            p.best_offer_note = "incl. used"
    p.model, p.gtin, p.mpn, p.sku = (text(k, True) for k in ("model", "gtin", "mpn", "sku"))
    for name in ("price", "list_price", "rating"):
        n = _number(raw.get(name))
        if n is not None and _number_on_page(n, page):
            setattr(p, name, n)
    if p.rating is not None and not 0 <= p.rating <= 5:
        p.rating = None
    count = _count(raw.get("rating_count"))
    if count is not None and _number_on_page(count, page):
        p.rating_count = int(count)
    if isinstance(raw.get("currency"), str) and re.fullmatch(r"[A-Z]{3}", raw["currency"].strip()):
        p.currency = raw["currency"].strip()
    # Verbatim only: "In stock" must not pass on a page that says "Out of stock".
    if (st := text("stock_text", True)) is not None:
        p.stock, p.stock_left = stock.from_text(st)
    if (ct := text("condition_text", True)) is not None:
        p.condition = stock.condition_from_text(ct)
    stars = raw.get("stars") if isinstance(raw.get("stars"), dict) else {}
    shown = {}
    for k, v in stars.items():
        n = _number(v)
        if str(k).strip()[:1] in "12345" and n is not None and _number_on_page(n, page):
            shown[int(str(k).strip()[0])] = n
    if len(shown) >= 3:  # a breakdown, not a stray number
        total = sum(shown.values())
        as_pct = all(v <= 100 for v in shown.values()) and 95 <= total <= 105
        p.stars = {s: round(v if as_pct else 100 * v / total) for s, v in sorted(shown.items(), reverse=True)} if total else {}
    p.features = [f for f in raw.get("features") or [] if isinstance(f, str) and _words_on_page(f, norm, 0.8)][:8]
    p.specs = {
        str(k): str(v) for k, v in (raw.get("specs") or {}).items()
        if isinstance(v, (str, int, float)) and _words_on_page(str(v), norm, 0.8)
    }  # fmt: skip
    p.review_snippets = [
        q for q in raw.get("review_snippets") or [] if isinstance(q, str) and _words_on_page(q, norm, 0.9)
    ][:3]
    p.sources = {f: "llm" for f in FIELDS if getattr(p, f) is not None}
    p.sources |= {f: "llm" for f in ("features", "specs", "review_snippets") if getattr(p, f)}
    return page_type, p


# ---- the call -------------------------------------------------------------


async def extract(
    page: str, url: str, client: httpx.AsyncClient, *, title: str | None = None
) -> tuple[str, Product] | None:
    """(page_type, grounded product) or None if the model couldn't be asked."""
    text = visible_text(page)
    if not text:
        return "other", Product(url=url)
    user = f"URL: {url}\nTitle: {title or ''}\n\nVisible text:\n{text[:MAX_TEXT]}"
    try:
        resp = await client.post(
            "https://api.deepseek.com/chat/completions",
            json={
                "model": MODEL,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": PROMPT}, {"role": "user", "content": user}],
            },
        )
        resp.raise_for_status()
        raw = json.loads(resp.json()["choices"][0]["message"]["content"])
    except (httpx.HTTPError, ValueError, KeyError):
        return None
    return ground(raw if isinstance(raw, dict) else {}, text, url)


def client() -> httpx.AsyncClient:
    key = os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        raise RuntimeError("DEEPSEEK_API_KEY is not set")
    return httpx.AsyncClient(headers={"Authorization": f"Bearer {key}"}, timeout=60)
