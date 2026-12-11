"""Amazon product pages (`/dp/ASIN`): price, ratings and what customers say.

Full review pages need a sign-in, but the product page itself carries:
the star rating and its histogram, Amazon's AI-generated "Customers say"
summary, and per-aspect insights (quality, sound quality, value for money,
...) with mention counts split positive/negative, a one-line summary and a
few review quotes each. The buy-box price only shows when Amazon delivers to
the visitor's location (a US exit for amazon.com).
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any
from urllib.parse import urlsplit

from .. import stock
from ..parsing import html_tree
from ..product import FIELDS, Product
from ..variant import size_of

#: A product ASIN ("B0" and 8 more) or a book's ISBN-10.
_ASIN = re.compile(r"B0[A-Z0-9]{8}|\d{9}[\dX]")
_ASIN_PATH = re.compile(r"/(?:dp|gp/product|gp/aw/d)/([A-Z0-9]{10})(?:[/?]|$)")
_MENTIONS = re.compile(r"([\d,]+) customers mention [^,]+, ([\d,]+) positive, ([\d,]+) negative")
_HISTOGRAM = re.compile(r"(\d+) percent of reviews have (\d) stars?")
_QUOTE = re.compile(r'"(.+?)"\s*Read more')
_SENTIMENTS = {"aspect-icon-positive": "positive", "aspect-icon-mixed": "mixed",
               "aspect-icon-negative": "negative"}


@dataclass
class Aspect:
    name: str
    sentiment: str | None  # positive | mixed | negative
    mentions: int | None
    positive: int | None
    negative: int | None
    summary: str | None
    quotes: list[str] = field(default_factory=list)


@dataclass
class AmazonProduct:
    asin: str | None
    title: str | None
    brand: str | None
    price: float | None
    currency: str | None
    list_price: float | None
    #: Amazon's wording, e.g. "Only 2 left in stock - order soon."
    availability: str | None
    #: in_stock | out_of_stock | preorder | backorder | unknown (see stock.py)
    stock_status: str
    stock_left: int | None
    #: "used" when the only buy box is a used offer (the price is for that).
    condition: str
    bought_past_month: str | None
    deliver_to: str | None
    rating: float | None
    rating_count: int | None
    #: Share of ratings per star, {5: 69, 4: 10, ...} (percent).
    stars: dict[int, int]
    customers_say: str | None
    aspects: list[Aspect]
    #: The buy-box seller, and "New & Used (35) from $197.99" as (35, 197.99).
    seller: str | None = None
    other_offers: tuple[int, float] | None = None
    #: The selected variant, {"color_name": "Black", "size_name": ...}.
    variant: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def is_product_url(url: str) -> bool:
    parts = urlsplit(url)
    return (parts.hostname or "").endswith("amazon.com") and bool(_ASIN_PATH.search(parts.path))


def product_page(url: str) -> str | None:
    """The /dp/ page for an amazon.com URL that names an ASIN another way
    (/clp/ASIN, a landing page Brave links to); None if it's already a
    product page or names no ASIN. Only the /dp/ page parses."""
    parts = urlsplit(url)
    if not (parts.hostname or "").endswith("amazon.com") or is_product_url(url):
        return None
    m = re.search(r"/clp/([A-Z0-9]{10})(?:[/?]|$)", parts.path)
    return asin_url(m.group(1)) if m else None


def asin_url(value: str) -> str | None:
    """The amazon.com product URL for an ASIN, or None if `value` isn't one."""
    value = value.strip()
    return f"https://www.amazon.com/dp/{value}" if _ASIN.fullmatch(value) else None


def _currency_code(symbol: str | None) -> str | None:
    return "USD" if symbol == "$" else symbol


def _text(el: Any) -> str:
    return " ".join(el.text_content().split()) if el is not None else ""


def _one(root: Any, xpath: str) -> str | None:
    for el in root.xpath(xpath):
        text = _text(el)
        if text:
            return text
    return None


def _int(text: str | None) -> int | None:
    digits = re.sub(r"[^\d]", "", text or "")
    return int(digits) if digits else None


def _money(text: str | None) -> tuple[float | None, str | None]:
    """"$1,197.99" -> (1197.99, "$"); "PKR4,962" -> (4962.0, "PKR")."""
    match = re.search(r"([^\d\s.,]*)\s*([\d,]+(?:\.\d+)?)", text or "")
    if not match:
        return None, None
    return float(match.group(2).replace(",", "")), match.group(1) or None


def parse_product(page: str, url: str = "") -> AmazonProduct | None:
    """The product page's facts; None if `page` isn't an Amazon product page."""
    root = html_tree(page)
    if root is None:
        return None
    for junk in root.xpath("//script|//style|//noscript"):
        junk.drop_tree()
    title = _one(root, '//*[@id="productTitle"]')
    if title is None:
        return None

    asin = next(iter(root.xpath('//input[@id="ASIN"]/@value')), None)
    if not asin and (m := _ASIN_PATH.search(urlsplit(url).path)):
        asin = m.group(1)

    brand = None
    for row in root.xpath('//*[@id="productOverview_feature_div"]//tr'):
        cells = [_text(c) for c in row.xpath("./td")]
        if len(cells) == 2 and cells[0].lower() == "brand":
            brand = cells[1]

    price, currency = _money(_one(root, '//*[contains(@class,"priceToPay")]'))
    list_price, _ = _money(
        _one(
            root,
            '//*[@id="corePriceDisplay_desktop_feature_div"]'
            '//*[contains(@class,"basisPrice") or @data-a-strike="true"]//*[@class="a-offscreen"]',
        )
    )
    if list_price == price:
        list_price = None

    rating_text = next(iter(root.xpath('//*[@id="acrPopover"]/@title')), None) or _one(
        root, '//*[@id="acrPopover"]'
    )
    rating = float(m.group(1)) if (m := re.search(r"(\d(?:\.\d)?)", rating_text or "")) else None

    stars: dict[int, int] = {}
    for label in root.xpath('//ul[@id="histogramTable"]//@aria-label'):
        if m := _HISTOGRAM.search(label):
            stars[int(m.group(2))] = int(m.group(1))

    availability = _one(root, '//*[@id="availability"]')
    if price is None and availability is None and "No featured offers available" in page:
        # No buy-box winner: other sellers only, under "See All Buying Options".
        availability = "No featured offers available"
    status, left = stock.from_text(availability)
    if status is None:
        # Some pages leave #availability empty; a working buy box means it's for sale.
        buy = root.xpath('//*[@id="add-to-cart-button" or @id="buy-now-button"]')
        status = "in_stock" if buy else "out_of_stock" if root.xpath(
            '//*[@id="outOfStock" or @id="outOfStockBuyBox_feature_div"]') else "unknown"
    used_only = bool(root.xpath('//*[@id="usedOnlyBuybox"]'))
    variant = {}
    for el in root.xpath('//*[starts-with(@id,"inline-twister-expanded-dimension-text-")]'):
        if text := _text(el):
            variant[el.get("id").removeprefix("inline-twister-expanded-dimension-text-")] = text

    return AmazonProduct(
        asin=asin,
        title=title,
        brand=brand,
        price=price,
        currency=currency,
        list_price=list_price,
        availability=availability,
        stock_status=status,
        stock_left=left,
        condition="used" if used_only else "new",
        variant=variant,
        bought_past_month=_one(root, '//*[contains(@id,"social-proofing-faceout-title")]'),
        seller=_seller(root),
        other_offers=_other_offers(root),
        deliver_to=_one(root, '//*[@id="glow-ingress-line2"]'),
        rating=rating,
        rating_count=_int(_one(root, '//*[@id="acrCustomerReviewText"]')),
        stars=dict(sorted(stars.items(), reverse=True)),
        customers_say=_one(root, '//*[@data-testid="overall-summary"]'),
        aspects=_aspects(root),
    )


def _aspects(root: Any) -> list[Aspect]:
    # The chips: name and sentiment icon, in Amazon's order.
    names: dict[str, str] = {}  # lowercased -> as shown
    sentiment: dict[str, str | None] = {}
    for label in root.xpath('//*[@data-testid="aspect-list"]//*[@data-testid="aspect-label"]'):
        name = re.sub(r"\s*\([\d.,]+K?\)$", "", _text(label))
        item, icon = label.getparent(), None
        while item is not None and icon is None:
            icons = item.xpath('.//*[starts-with(@data-testid,"aspect-icon-")]/@data-testid')
            icon = icons[0] if icons else None
            item = item.getparent()
        names.setdefault(name.lower(), name)
        sentiment[name.lower()] = _SENTIMENTS.get(icon or "")
    # The detail sheets: counts, a summary and quotes per aspect.
    aspects = []
    for sheet in root.xpath('//*[starts-with(@data-testid,"bottomsheet-content-")]'):
        key = sheet.get("data-testid").removeprefix("bottomsheet-content-")
        counts = _MENTIONS.search(_one(sheet, './/*[@data-testid="mentions-inline"]') or "")
        mentions, positive, negative = (_int(g) for g in counts.groups()) if counts else (None,) * 3
        summary = _one(sheet, './/*[@data-testid="aspect-summary"]')
        # Quotes follow the summary; before it is the quoted aspect name.
        tail = _text(sheet).split(summary, 1)[-1] if summary else _text(sheet)
        aspects.append(
            Aspect(
                name=names.get(key, key.capitalize()),
                sentiment=sentiment.get(key),
                mentions=mentions,
                positive=positive,
                negative=negative,
                summary=summary,
                quotes=[q.strip(" .") for q in _QUOTE.findall(tail)],
            )
        )
    return aspects


# ---- as a Document --------------------------------------------------------


def to_markdown(p: AmazonProduct, max_quotes: int = 2) -> str:
    lines = [f"# {p.title}", ""]
    facts = [f"ASIN {p.asin}" if p.asin else None, f"Brand: {p.brand}" if p.brand else None]
    if p.price is not None:
        price = f"Price: {p.currency or ''}{p.price:,.2f}"
        if p.list_price:
            price += f" (list {p.currency or ''}{p.list_price:,.2f})"
        facts.append(price)
    elif p.availability == "No featured offers available":
        facts.append("Price: no featured offer (Amazon lists other sellers under 'See All Buying Options')")
    else:
        facts.append(f"Price: not shown (delivery location: {p.deliver_to or 'unknown'})")
    stock_line = f"Stock: {p.stock_status}" + (f' ("{p.availability}")' if p.availability else "")
    facts += [stock_line, "Condition: used (only used offers in the buy box)" if p.condition == "used" else None,
              p.bought_past_month]
    lines.append(" | ".join(f for f in facts if f))

    lines += ["", "## Ratings"]
    if p.rating is not None:
        count = f" from {p.rating_count:,} ratings" if p.rating_count else ""
        lines.append(f"{p.rating} out of 5{count}")
    if p.stars:
        lines.append(" · ".join(f"{s}★ {pct}%" for s, pct in p.stars.items()))

    if p.customers_say:
        lines += ["", "## Customers say (Amazon's AI summary of the reviews)", p.customers_say]

    if p.aspects:
        lines += ["", "## What customers mention", "",
                  "| Aspect | Sentiment | Mentions | Positive | Negative |", "|---|---|---|---|---|"]
        for a in p.aspects:
            share = f" ({100 * a.positive // a.mentions}%)" if a.positive and a.mentions else ""
            lines.append(
                f"| {a.name} | {a.sentiment or '-'} | {a.mentions or '-'} | "
                f"{a.positive if a.positive is not None else '-'}{share} | "
                f"{a.negative if a.negative is not None else '-'} |"
            )
        for a in p.aspects:
            lines += ["", f"### {a.name}"]
            if a.summary:
                lines.append(a.summary)
            lines += [f'> "{q}"' for q in a.quotes[:max_quotes]]
    return "\n".join(lines)


def _seller(root: Any) -> str | None:
    named = _one(root, '//*[@id="sellerProfileTriggerId"]')
    if named:
        return named
    box = _one(root, '//*[@id="merchantInfoFeature_feature_div" or @id="tabular-buybox"]') or ""
    m = re.search(r"Sold by\s+(Amazon\.com)", box)
    return m.group(1) if m else None


def _other_offers(root: Any) -> tuple[int, float] | None:
    text = _one(root, '//*[@id="aod-ingress-link"]') or ""
    m = re.search(r"\((\d+)\)\s*from\s*\$([\d,]+(?:\.\d+)?)", text)
    return (int(m.group(1)), float(m.group(2).replace(",", ""))) if m else None


def to_product(p: AmazonProduct, url: str) -> Product:
    """As the store-neutral record (the review analysis stays Amazon's own)."""
    rec = Product(
        url=url, name=p.title, brand=p.brand, asin=p.asin, price=p.price,
        currency=_currency_code(p.currency), list_price=p.list_price,
        condition=p.condition, stock=p.stock_status, stock_left=p.stock_left,
        color=p.variant.get("color_name"),
        size=size_of(p.variant.get("size_name")) or (p.variant.get("size_name") if len(p.variant.get("size_name") or "") <= 12 else None),
        capacity=next((v for k, v in p.variant.items() if k in ("capacity_name", "style_name", "size_name")
                       and re.search(r"\d\s*(gb|tb|qt|quart|oz|ml|l)\b", v, re.I)), None),
        rating=p.rating, rating_count=p.rating_count, stars=dict(p.stars), seller=p.seller,
        offer_count=p.other_offers[0] if p.other_offers else None,
        best_offer_price=p.other_offers[1] if p.other_offers else None,
        best_offer_note="new & used" if p.other_offers else None,
        review_snippets=[q for a in p.aspects for q in a.quotes[:1]][:3],
    )
    rec.sources = {f: "amazon" for f in FIELDS if getattr(rec, f) is not None}
    return rec


def metadata(p: AmazonProduct) -> dict[str, Any]:
    """Flat facts for Document metadata (vector stores want flat values)."""
    m: dict[str, Any] = {
        "amazon_asin": p.asin,
        "product_name": p.title,
        "product_brand": p.brand,
        "product_price": p.price,
        "product_currency": _currency_code(p.currency),
        "product_list_price": p.list_price,
        "product_stock": p.stock_status,
        "product_stock_left": p.stock_left,
        "product_condition": p.condition,
        "product_rating": p.rating,
        "product_rating_count": p.rating_count,
        # Why there's no price (Amazon hides it outside its delivery area).
        "deliver_to": p.deliver_to if p.price is None else None,
    }
    for star, pct in p.stars.items():
        m[f"stars_{star}_pct"] = pct
    for kind in ("positive", "mixed", "negative"):
        names = [a.name for a in p.aspects if a.sentiment == kind]
        if names:
            m[f"aspects_{kind}"] = ", ".join(names)
    return {k: v for k, v in m.items() if v is not None}
