"""Structured facts a page declares about itself (schema.org JSON-LD)."""

from __future__ import annotations

import json
from typing import Any

from lxml import html as lxml_html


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


def product_facts(page: str) -> dict[str, Any]:
    """The page's main Product as flat metadata (`product_*` keys), if it
    declares one: name, brand, price, currency, availability, rating."""
    products = [n for n in json_ld(page) if _types(n) & {"Product", "ProductGroup"}]
    if not products:
        return {}
    p = products[0]
    facts: dict[str, Any] = {
        "product_name": _name(p.get("name")),
        "product_brand": _name(p.get("brand")),
        "product_sku": _name(p.get("sku") or p.get("gtin13") or p.get("gtin12") or p.get("mpn")),
    }
    offer = _first(p.get("offers"))
    if isinstance(offer, dict):
        price = offer.get("price", offer.get("lowPrice"))
        if price is None and isinstance(offer.get("priceSpecification"), dict):
            price = offer["priceSpecification"].get("price")
        facts["product_price"] = _number(price)
        facts["product_currency"] = _name(offer.get("priceCurrency"))
        availability = _name(offer.get("availability"))
        facts["product_availability"] = availability.rsplit("/", 1)[-1] if availability else None
    rating = p.get("aggregateRating")
    if isinstance(rating, dict):
        facts["product_rating"] = _number(rating.get("ratingValue"))
        facts["product_rating_count"] = _number(rating.get("reviewCount") or rating.get("ratingCount"))
    return {k: v for k, v in facts.items() if v is not None}
