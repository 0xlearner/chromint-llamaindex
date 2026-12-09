"""One product record for every store, whichever way it was extracted.

Each field remembers where it came from (`sources`: field -> "amazon",
"recipe", "json-ld", "microdata", "opengraph", "llm"), so the agent and the
recipe builder can tell a declared price from an inferred one.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Any

#: Fields a record is merged on, in display order.
FIELDS = (
    "name", "brand", "model", "gtin", "mpn", "sku", "asin",
    "color", "size", "capacity",
    "price", "currency", "list_price", "condition", "stock", "stock_left",
    "seller", "shipping", "best_offer_price", "offer_count", "best_offer_note", "rating", "rating_count",
)  # fmt: skip


@dataclass
class Product:
    url: str
    name: str | None = None
    brand: str | None = None
    model: str | None = None
    #: Identifiers, the surest way to match one product across stores.
    gtin: str | None = None
    mpn: str | None = None
    sku: str | None = None
    asin: str | None = None
    #: The variant this page is for (the selected option).
    color: str | None = None
    size: str | None = None
    capacity: str | None = None
    price: float | None = None
    currency: str | None = None
    list_price: float | None = None
    #: new | used | refurbished | open_box | damaged
    condition: str | None = None
    #: in_stock | out_of_stock | preorder | backorder | unknown
    stock: str | None = None
    stock_left: int | None = None
    #: The main (buy-box) seller.
    seller: str | None = None
    shipping: str | None = None
    #: The lowest offer from any seller and how many offers there are
    #: ("New & Used (35) from $197.99"); the note says what it covers.
    best_offer_price: float | None = None
    offer_count: int | None = None
    best_offer_note: str | None = None
    rating: float | None = None
    rating_count: int | None = None
    #: Share of ratings per star, {5: 69, ...} (percent).
    stars: dict[int, int] = field(default_factory=dict)
    features: list[str] = field(default_factory=list)
    specs: dict[str, str] = field(default_factory=dict)
    review_snippets: list[str] = field(default_factory=list)
    sources: dict[str, str] = field(default_factory=dict)

    def fill(self, other: Product | None, source: str | None = None) -> Product:
        """Take `other`'s values for fields this record lacks."""
        if other is None:
            return self
        for name in FIELDS:
            if getattr(self, name) is None and getattr(other, name) is not None:
                setattr(self, name, getattr(other, name))
                self.sources[name] = source or other.sources.get(name, "?")
        for name in ("stars", "features", "specs", "review_snippets"):
            if not getattr(self, name) and getattr(other, name):
                setattr(self, name, getattr(other, name))
                self.sources[name] = source or other.sources.get(name, "?")
        return self

    def missing(self, *names: str) -> list[str]:
        return [n for n in names if getattr(self, n) is None]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Product:
        known = {f.name for f in fields(cls)}
        p = cls(**{k: v for k, v in data.items() if k in known})
        p.stars = {int(k): v for k, v in p.stars.items()}
        return p

    def metadata(self) -> dict[str, Any]:
        """Flat `product_*` facts for Document metadata."""
        m = {f"product_{n}": getattr(self, n) for n in FIELDS}
        m["product_rating_count"] = self.rating_count
        for star, pct in self.stars.items():
            m[f"stars_{star}_pct"] = pct
        return {k: v for k, v in m.items() if v is not None}

    def to_markdown(self) -> str:
        cur = "$" if self.currency in (None, "USD", "$") else f"{self.currency} "

        def money(v: float | None) -> str | None:
            return f"{cur}{v:,.2f}" if v is not None else None

        lines = [f"# {self.name or self.url}", ""]
        ids = ", ".join(f"{n.upper()} {getattr(self, n)}" for n in ("gtin", "mpn", "asin", "sku") if getattr(self, n))
        rows = [
            ("Brand", self.brand), ("Model", self.model), ("Identifiers", ids or None),
            ("Variant", " · ".join(x for x in (self.color, self.capacity, self.size) if x) or None),
            ("Price", money(self.price) or "not shown on the page"),
            ("List price", money(self.list_price)), ("Condition", self.condition),
            ("Stock", self.stock and self.stock + (f" ({self.stock_left} left)" if self.stock_left else "")),
            ("Seller", self.seller), ("Shipping", self.shipping),
            ("Any seller", self.best_offer_price is not None and f"from {money(self.best_offer_price)}"
             + (f" ({self.offer_count} offers{', ' + self.best_offer_note if self.best_offer_note else ''})"
                if self.offer_count else "") or None),
            ("Rating", self.rating is not None and f"{self.rating} out of 5"
             + (f" from {self.rating_count:,} ratings" if self.rating_count else "") or None),
        ]  # fmt: skip
        lines += [f"- {k}: {v}" for k, v in rows if v]
        if self.stars:
            lines.append("- Stars: " + " · ".join(f"{s}★ {p}%" for s, p in self.stars.items()))
        if self.features:
            lines += ["", "## Features", *[f"- {x}" for x in self.features[:12]]]
        if self.specs:
            lines += ["", "## Specs", *[f"- {k}: {v}" for k, v in list(self.specs.items())[:20]]]
        if self.review_snippets:
            lines += ["", "## From reviews", *[f'> "{x}"' for x in self.review_snippets[:4]]]
        inferred = sorted(k for k, v in self.sources.items() if v == "llm")
        if inferred:
            lines += ["", f"(read by a model from the page text, checked against it: {', '.join(inferred)})"]
        return "\n".join(lines)
