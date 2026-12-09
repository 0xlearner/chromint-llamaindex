"""Structured facts a page declares about itself: schema.org JSON-LD,
microdata and OpenGraph product tags."""

from __future__ import annotations

import json
from typing import Any

from lxml import html as lxml_html

from . import stock
from .product import FIELDS, Product


def json_ld(page: str) -> list[dict[str, Any]]:
    """Every JSON-LD object in the page, `@graph`s and lists flattened."""
    try:
        root = lxml_html.document_fromstring(page) if page.strip() else None
    except Exception:
        return []
    if root is None:
        return []
    out: list[dict[str, Any]] = []

    def add(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                add(item)
        elif isinstance(node, dict):
            if "@graph" in node:
                add(node["@graph"])
            if "@type" in node:
                out.append(node)

    for script in root.xpath('//script[@type="application/ld+json"]'):
        try:
            add(json.loads(script.text or ""))
        except ValueError:
            continue
    return out


def _types(node: dict[str, Any]) -> set[str]:
    t = node.get("@type")
    return set(t) if isinstance(t, list) else {t}


def _first(value: Any) -> Any:
    return value[0] if isinstance(value, list) and value else value


def _name(value: Any) -> str | None:
    value = _first(value)
    if isinstance(value, dict):
        value = value.get("name")
    return str(value) if value not in (None, "") else None


def _number(value: Any) -> float | None:
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _int(value: Any) -> int | None:
    n = _number(value)
    return int(n) if n is not None else None


def _offer(node: dict[str, Any]) -> dict[str, Any] | None:
    """The offer to quote: the first with a price (AggregateOffer counts)."""
    offers = node.get("offers")
    offers = offers if isinstance(offers, list) else [offers]
    priced = [o for o in offers if isinstance(o, dict) and _offer_price(o) is not None]
    return priced[0] if priced else next((o for o in offers if isinstance(o, dict)), None)


def _offer_price(o: dict[str, Any]) -> float | None:
    price = o.get("price", o.get("lowPrice"))
    if price is None and isinstance(o.get("priceSpecification"), dict):
        price = o["priceSpecification"].get("price")
    if price is None and isinstance(o.get("priceSpecification"), list) and o["priceSpecification"]:
        price = _first(o["priceSpecification"]).get("price")
    return _number(price)


def from_json_ld(page: str, url: str = "") -> Product | None:
    nodes = [n for n in json_ld(page) if _types(n) & {"Product", "ProductGroup"}]
    if not nodes:
        return None
    # Prefer a node that has a price (a ProductGroup's may sit on its variants).
    def priced(n: dict[str, Any]) -> dict[str, Any] | None:
        o = _offer(n)
        if o and _offer_price(o) is not None:
            return n
        for v in n.get("hasVariant") or []:
            if isinstance(v, dict) and (o := _offer(v)) and _offer_price(o) is not None:
                return {**v, "name": v.get("name") or n.get("name"), "brand": v.get("brand") or n.get("brand")}
        return None

    node = next((x for n in nodes if (x := priced(n))), nodes[0])
    p = Product(url=url, name=_name(node.get("name")), brand=_name(node.get("brand")),
                model=_name(node.get("model")), mpn=_name(node.get("mpn")), sku=_name(node.get("sku")),
                color=_name(node.get("color")), size=_name(node.get("size")))  # fmt: skip
    p.gtin = next((_name(node.get(k)) for k in ("gtin", "gtin13", "gtin12", "gtin14", "gtin8") if node.get(k)), None)
    offer = _offer(node)
    offers = node.get("offers") if isinstance(node.get("offers"), list) else [node.get("offers")]
    priced = [x for o in offers if isinstance(o, dict) and (x := _offer_price(o)) is not None]
    if isinstance(offer, dict) and offer.get("lowPrice") is not None and _int(offer.get("offerCount")):
        p.best_offer_price, p.offer_count = _number(offer.get("lowPrice")), _int(offer.get("offerCount"))
    elif len(priced) > 1:
        p.best_offer_price, p.offer_count = min(priced), len(priced)
    if offer:
        p.price = _offer_price(offer)
        p.currency = _name(offer.get("priceCurrency"))
        p.stock = stock.from_schema(_name(offer.get("availability")))
        p.condition = stock.condition_from_schema(_name(offer.get("itemCondition")))
        p.seller = _name(offer.get("seller"))
        ship = _first(offer.get("shippingDetails"))
        if isinstance(ship, dict) and isinstance(ship.get("shippingRate"), dict):
            cost = _number(ship["shippingRate"].get("value"))
            p.shipping = "free" if cost == 0 else (f"{cost:.2f}" if cost is not None else None)
    rating = node.get("aggregateRating")
    if isinstance(rating, dict):
        p.rating = _number(rating.get("ratingValue"))
        p.rating_count = _int(rating.get("reviewCount") or rating.get("ratingCount"))
    for prop in node.get("additionalProperty") or []:
        if isinstance(prop, dict) and prop.get("name") and prop.get("value") not in (None, ""):
            p.specs[str(prop["name"])] = str(prop["value"])
    for review in (node.get("review") or [])[:4] if isinstance(node.get("review"), list) else []:
        body = isinstance(review, dict) and (review.get("reviewBody") or review.get("description"))
        if body:
            p.review_snippets.append(" ".join(str(body).split())[:300])
    p.sources = {f: "json-ld" for f in FIELDS if getattr(p, f) is not None}
    p.sources |= {f: "json-ld" for f in ("specs", "review_snippets") if getattr(p, f)}
    return p


def _tree(page: str) -> Any:
    try:
        return lxml_html.document_fromstring(page) if page.strip() else None
    except Exception:
        return None


def from_microdata(page: str, url: str = "", root: Any = None) -> Product | None:
    root = root if root is not None else _tree(page)
    scope = root.xpath('//*[@itemscope][contains(@itemtype,"schema.org/Product")]') if root is not None else []
    if not scope:
        return None
    node = scope[0]

    own = {"offers", "brand", "aggregateRating", "manufacturer"}

    def belongs(el: Any) -> bool:
        # Its nearest scope is the product, or one of the product's own parts
        # (not a breadcrumb or a related product nested inside it).
        for anc in el.iterancestors():
            if anc is node:
                return True
            if anc.get("itemscope") is not None:
                return anc.get("itemprop") in own and belongs(anc)
        return False

    def prop(name: str) -> str | None:
        for el in node.xpath(f'.//*[@itemprop="{name}"]'):
            if not belongs(el):
                continue
            value = el.get("content") or el.get("href") or el.get("value") or el.text_content()
            if value and value.strip():
                return " ".join(value.split())
        return None

    p = Product(url=url, name=prop("name"), brand=prop("brand"), mpn=prop("mpn"), sku=prop("sku"),
                gtin=prop("gtin13") or prop("gtin12") or prop("gtin"), price=_number(prop("price")),
                currency=prop("priceCurrency"), stock=stock.from_schema(prop("availability")),
                rating=_number(prop("ratingValue")), rating_count=_int(prop("reviewCount") or prop("ratingCount")))  # fmt: skip
    p.sources = {f: "microdata" for f in FIELDS if getattr(p, f) is not None}
    return p


def from_opengraph(page: str, url: str = "", root: Any = None) -> Product | None:
    root = root if root is not None else _tree(page)
    if root is None:
        return None
    meta = {m.get("property"): m.get("content") for m in root.xpath("//meta[@property][@content]")}
    price = meta.get("product:price:amount") or meta.get("og:price:amount")
    if price is None:
        return None  # og:title alone doesn't make a product page
    p = Product(url=url, name=meta.get("og:title"), brand=meta.get("product:brand"), price=_number(price),
                currency=meta.get("product:price:currency") or meta.get("og:price:currency"),
                stock=stock.from_schema(meta.get("product:availability")),
                condition=stock.condition_from_schema(meta.get("product:condition")) or meta.get("product:condition"))  # fmt: skip
    p.sources = {f: "opengraph" for f in FIELDS if getattr(p, f) is not None}
    return p


def structured(page: str, url: str = "") -> Product | None:
    """What the page declares about itself: JSON-LD, then microdata, then
    OpenGraph, each filling what the one before left empty."""
    root = _tree(page)
    found = [x for x in (from_json_ld(page, url), from_microdata(page, url, root), from_opengraph(page, url, root)) if x]
    if not found:
        return None
    first = found[0]
    for other in found[1:]:
        first.fill(other)
    # Store templates often put the store in "brand" ("Dyson Pakistan Store",
    # "megagamespk"): keep a brand only if the product's name carries it.
    if first.brand and first.name and first.brand.lower() not in first.name.lower():
        first.brand = None
        first.sources.pop("brand", None)
    return first


def product_facts(page: str) -> dict[str, Any]:
    """The page's declared Product as flat `product_*` metadata, if any."""
    p = structured(page)
    return p.metadata() if p else {}
