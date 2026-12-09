"""One stock vocabulary for every source: Amazon's buy-box wording,
schema.org `availability` values (JSON-LD, Brave's offers).

    in_stock | out_of_stock | preorder | backorder | unknown
"""

from __future__ import annotations

import re

STATUSES = ("in_stock", "out_of_stock", "preorder", "backorder", "unknown")

#: schema.org ItemAvailability -> status.
_SCHEMA = {
    "instock": "in_stock", "limitedavailability": "in_stock", "onlineonly": "in_stock",
    "instoreonly": "in_stock", "outofstock": "out_of_stock", "soldout": "out_of_stock",
    "discontinued": "out_of_stock", "preorder": "preorder", "presale": "preorder",
    "backorder": "backorder",
}  # fmt: skip

#: Wording on product pages, checked in order (first match wins).
_TEXT = [
    (r"temporarily out of stock|available to ship in|usually ships within \d+ to \d+ (weeks|months)", "backorder"),
    (r"currently unavailable|out of stock|sold out|no longer available|discontinued|"
     r"(email|notify) me when (it'?s )?(available|back)|notify me", "out_of_stock"),
    (r"pre-?order|will be released on|available for pre", "preorder"),
    (r"in stock|left in stock|available now|ships (today|tomorrow|within)|in-stock|"
     r"(stock|availability)( info| status)?\s*:\s*available|^\s*available\s*$", "in_stock"),
]
_LEFT = re.compile(r"only (\d+) left", re.I)


def from_schema(value: object) -> str | None:
    """'https://schema.org/InStock' / 'InStock' / 'instock' -> 'in_stock'."""
    if not isinstance(value, str) or not value.strip():
        return None
    return _SCHEMA.get(value.rsplit("/", 1)[-1].strip().lower().replace("_", ""), "unknown")


def from_text(text: str | None) -> tuple[str | None, int | None]:
    """Product-page wording -> (status, units left if stated)."""
    if not text:
        return None, None
    lower = text.lower()
    left = int(m.group(1)) if (m := _LEFT.search(lower)) else None
    for pattern, status in _TEXT:
        if re.search(pattern, lower):
            return status, left
    return ("in_stock" if left else "unknown"), left


#: Offer condition: new | used | refurbished | open_box | damaged.
_CONDITION_SCHEMA = {
    "newcondition": "new", "usedcondition": "used",
    "refurbishedcondition": "refurbished", "damagedcondition": "damaged",
}  # fmt: skip
_CONDITION_TEXT = [
    (r"open[- ]box", "open_box"),
    (r"renewed|refurbished|reconditioned", "refurbished"),
    (r"\bused\b|pre-?owned|second[- ]hand", "used"),
    (r"\bdamaged\b", "damaged"),
    (r"\bnew\b|brand[- ]new|sealed", "new"),
]


def condition_from_schema(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return _CONDITION_SCHEMA.get(value.rsplit("/", 1)[-1].strip().lower())


def condition_from_text(text: str | None) -> str | None:
    if not text:
        return None
    lower = text.lower()
    return next((c for pattern, c in _CONDITION_TEXT if re.search(pattern, lower)), None)
