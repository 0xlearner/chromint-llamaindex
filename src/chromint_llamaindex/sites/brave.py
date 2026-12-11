"""Brave Search over plain HTTP: no browser, no captcha.

Ported from brave-search-api (Rust). Brave Search is a SvelteKit app; the
results page loads its data from `/search/__data.json` (devalue-encoded),
which chromint's Chrome-exact HTTP client gets with a 200 where curl gets a
429, and where Brave's HTML page may be asking this IP for a captcha. No
session is needed: Brave sets no cookies.

Results come with Brave's own product data (retailer price, offers, rating)
for shop pages, so a price comparison needs no visit to the shops. Result
links are cloaked (`/go/v1/<token>`); one 142-byte 302 each resolves them
without touching the destination.
"""

from __future__ import annotations

import asyncio
import html
import re
from dataclasses import asdict, dataclass, field
from typing import Any
from urllib.parse import parse_qs, quote_plus, urlsplit

from chromint import ChromintError, RequestKind, Response
from chromint.http import Client

from .. import stock

ORIGIN = "https://search.brave.com"
_TAGS = re.compile(r"<[^>]+>")


class BraveBlocked(Exception):
    """Brave refused the request (rate limit, fingerprint, or a query it
    refuses by policy). Not solved: back off, or try another exit."""


# ---- devalue (SvelteKit's flattened JSON) ---------------------------------


def unflatten(values: list[Any]) -> Any:
    """Rebuild a devalue "flattened" array: index 0 is the root, every field
    and element is an index into the array, negatives are sentinels."""
    cache: dict[int, Any] = {}

    def hydrate(i: int) -> Any:
        if i in (-1, -2, -3, -4, -5):  # undefined, hole, NaN, ±Infinity
            return None
        if i == -6:  # -0
            return 0
        if i in cache:
            return cache[i]
        raw = values[i]
        if isinstance(raw, list):
            if raw and isinstance(raw[0], str):  # a typed value
                tag = raw[0]
                if tag == "Set":
                    out: Any = [hydrate(x) for x in raw[1:]]
                elif tag in ("Map", "null"):
                    out = {}
                    for k in range(1, len(raw), 2):
                        key = hydrate(raw[k]) if tag == "Map" else raw[k]
                        out[str(key)] = hydrate(raw[k + 1]) if k + 1 < len(raw) else None
                else:  # Date, BigInt, RegExp, URL, URLSearchParams, Object
                    out = raw[1] if len(raw) > 1 else None
            else:
                out = [hydrate(x) for x in raw]
        elif isinstance(raw, dict):
            out = {k: hydrate(v) for k, v in raw.items()}
        else:
            out = raw
        cache[i] = out
        return out

    return hydrate(0)


def page_node(doc: dict[str, Any]) -> dict[str, Any]:
    """The page node of a `__data.json` document."""
    if doc.get("type") != "data":
        raise BraveBlocked(f"unexpected __data.json type {doc.get('type')!r}")
    nodes = [unflatten(n["data"]) for n in doc.get("nodes", []) if n and n.get("type") == "data"]
    if not nodes:
        raise BraveBlocked("__data.json had no page node")
    return nodes[-1]


# ---- results --------------------------------------------------------------


@dataclass
class Product:
    name: str | None
    url: str | None
    price: float | None
    currency: str | None
    #: The lowest and highest of the offers Brave lists for this store.
    price_min: float | None
    price_max: float | None
    rating: float | None
    review_count: int | None
    #: in_stock | out_of_stock | ... when Brave's offer data says (often absent).
    stock: str | None = None


@dataclass
class StoreRank:
    """Where a store's product listing ranks for the query."""

    store: str
    host: str | None
    #: 1-based rank among store listings, and position in all results.
    store_rank: int
    position: int
    #: Every position this store holds on the page, e.g. [2, 4, 11].
    positions: list[int]
    price: float | None
    currency: str | None
    stock: str | None
    url: str | None


@dataclass
class Result:
    position: int
    title: str
    #: The destination when known (product data or a resolved link); else None.
    url: str | None
    host: str | None
    site: str | None
    #: generic | product | product_cluster | article | faq | ...
    subtype: str | None
    description: str
    age: str | None
    product: Product | None = None
    go: str | None = None  # the cloaked /go/v1 path


@dataclass
class SearchPage:
    query: str
    country: str | None
    altered_query: str | None
    results: list[Result] = field(default_factory=list)
    discussions: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self) | {"stores": [asdict(x) for x in self.stores()]}

    def stores(self) -> list[StoreRank]:
        """Stores with a priced product listing, in the order Brave ranks
        them (by each store's first appearance)."""
        ranks: dict[str, StoreRank] = {}
        for r in self.results:
            p = r.product
            if p is None or p.price is None:
                continue
            store = r.site or r.host or "?"
            if store in ranks:
                ranks[store].positions.append(r.position)
                continue
            ranks[store] = StoreRank(store, r.host, len(ranks) + 1, r.position, [r.position],
                                     p.price, p.currency, p.stock, p.url or r.url)
        return list(ranks.values())


def _clean(text: Any) -> str:
    return " ".join(html.unescape(_TAGS.sub("", str(text or ""))).split())


def _float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _product(p: dict[str, Any] | None) -> Product | None:
    if not p:
        return None
    offers = [o for o in p.get("offers") or [] if isinstance(o, dict)]
    prices = sorted(x for o in offers if (x := _float(o.get("price"))) is not None)
    rating = p.get("rating") or {}
    currency = next((o.get("priceCurrency") for o in offers if o.get("priceCurrency")), None)
    count = rating.get("reviewCount")
    stock_value = p.get("availability") or next(
        (o["availability"] for o in offers if o.get("availability")), None
    )
    return Product(
        name=_clean(p.get("name")) or None,
        url=p.get("url"),
        price=_float(p.get("price")),
        currency=currency,
        price_min=prices[0] if prices else None,
        price_max=prices[-1] if prices else None,
        rating=_float(rating.get("ratingValue")),
        review_count=int(count) if isinstance(count, (int, float)) else None,
        stock=stock.from_schema(stock_value),
    )


def parse_page(query: str, node: dict[str, Any]) -> SearchPage:
    resp = (node.get("body") or {}).get("response") or {}
    q = resp.get("query") or {}
    results = []
    for i, r in enumerate((resp.get("web") or {}).get("results") or [], 1):
        meta = r.get("meta_url") or {}
        url = r.get("url") or ""
        cloaked = url.startswith("/go/")
        product = _product(r.get("product"))
        results.append(
            Result(
                position=i,
                title=_clean(r.get("title")),
                url=None if cloaked else url or None,
                host=meta.get("hostname"),
                site=(r.get("profile") or {}).get("name"),
                subtype=r.get("subtype"),
                description=_clean(r.get("description")),
                age=r.get("age") or r.get("page_age"),
                product=product,
                go=url if cloaked else None,
            )
        )
        if results[-1].url is None and product and product.url:
            results[-1].url = product.url  # the store's own product URL
    discussions = [
        {"title": _clean(d.get("title")), "url": d.get("url"), "forum": (d.get("data") or {}).get("forum_name")}
        for d in (resp.get("discussions") or {}).get("results") or []
    ]
    return SearchPage(query, q.get("country"), q.get("altered"), results, discussions)


def is_search_url(url: str) -> bool:
    parts = urlsplit(url)
    return parts.hostname == "search.brave.com" and parts.path in ("/search", "/search/")


def query_of(url: str) -> str:
    return (parse_qs(urlsplit(url).query).get("q") or [""])[0]


# ---- client ---------------------------------------------------------------


class BraveSearch:
    """`await BraveSearch().search("sony wh-1000xm5 price")`"""

    def __init__(
        self,
        *,
        country: str = "us",
        proxy: str | None = None,
        os: str = "linux",
        timeout: float = 30.0,
    ) -> None:
        self.country = country
        self._client = Client(chrome="latest", os=os, proxy=proxy, timeout=timeout)
        # Link resolving reads the 302's Location: never follow it.
        self._go = Client(chrome="latest", os=os, proxy=proxy, timeout=timeout, max_redirects=0)

    async def search(self, query: str, *, page: int = 0, resolve: int = 20) -> SearchPage:
        """One results page (about 20 results). `resolve`: how many of the
        top cloaked links to resolve to their destination."""
        qs = f"q={quote_plus(query)}&source=web" + (f"&offset={page}" if page else "")
        url = f"{ORIGIN}/search/__data.json?{qs}&x-sveltekit-invalidated=01"
        headers = {"referer": f"{ORIGIN}/search?{qs}", "cookie": f"country={self.country}"}
        try:
            r = await self._client.get(url, kind=RequestKind.fetch(), headers=headers)
        except ChromintError as exc:
            raise BraveBlocked(f"request failed: {exc}") from exc
        _check(r)
        result = parse_page(query, page_node(r.json()))
        await self._resolve([x for x in result.results if x.url is None and x.go][:resolve])
        return result

    async def _resolve(self, results: list[Result]) -> None:
        async def one(res: Result) -> None:
            try:
                r = await self._go.get(
                    f"{ORIGIN}{res.go}?r=1",
                    kind=RequestKind.navigate(site="same-origin"),
                    headers={"referer": f"{ORIGIN}/go/v1"},
                )
            except ChromintError:
                return
            if 300 <= r.status < 400 and r.header("location"):
                res.url = r.header("location")

        await asyncio.gather(*(one(x) for x in results))


def _check(r: Response) -> None:
    """Raise BraveBlocked unless `r` is Brave's JSON."""
    status, content_type = r.status, r.header("content-type") or ""
    if status == 429:
        body = r.text()
        if "hash_function_params" in body or '"set_token"' in body:
            raise BraveBlocked("rate limited; Brave offered its proof-of-work captcha (not solved)")
        if "Request refused" in body:
            raise BraveBlocked("429 'Request refused' (fingerprint, IP reputation or a refused query)")
        raise BraveBlocked("429 rate limited")
    if status >= 400:
        raise BraveBlocked(f"HTTP {status}")
    if "json" not in content_type:
        raise BraveBlocked(f"expected JSON, got {content_type or 'no content type'}")


# ---- as text --------------------------------------------------------------


def _money(value: float | None, currency: str | None) -> str:
    if value is None:
        return "?"
    return f"${value:,.2f}" if currency in (None, "USD") else f"{value:,.2f} {currency}"


def to_markdown(page: SearchPage) -> str:
    lines = [f"# Brave Search: {page.query}"]
    if page.altered_query:
        lines.append(f"(searched for: {page.altered_query})")
    stores = page.stores()
    if stores:
        lines += ["", "## Stores in the results (in Brave's order)", "",
                  "| Store rank | Result # | Store | Price | Offers | Stock | Rating | Product |",
                  "|---|---|---|---|---|---|---|---|"]
        by_position = {r.position: r for r in page.results}
        for st in stores:
            p = by_position[st.position].product
            assert p is not None
            offers = (
                f"{_money(p.price_min, p.currency)}–{_money(p.price_max, p.currency)}"
                if p.price_min is not None and p.price_min != p.price_max
                else ""
            )
            rating = f"{p.rating}★ ({p.review_count:,})" if p.rating and p.review_count else (
                f"{p.rating}★" if p.rating else "")
            where = ", ".join(map(str, st.positions))
            lines.append(
                f"| {st.store_rank} | {where} | {st.store} | {_money(st.price, st.currency)} | {offers} | "
                f"{st.stock or 'not stated'} | {rating} | {st.url or ''} |"
            )
        cheapest = min(stores, key=lambda x: x.price or float("inf"))
        lines += ["", f"Top store: {stores[0].store} (result #{stores[0].position}). "
                      f"Cheapest: {cheapest.store} at {_money(cheapest.price, cheapest.currency)} "
                      f"(result #{cheapest.position})."]
    lines += ["", "## Results", ""]
    for r in page.results:
        tag = f" [{r.subtype}]" if r.subtype and r.subtype != "generic" else ""
        lines.append(f"{r.position}. **{r.title}**{tag} ({r.site or r.host})")
        lines.append(f"   {r.url or '(link not resolved)'}")
        if r.description:
            lines.append(f"   {r.description[:300]}")
    if page.discussions:
        lines += ["", "## Discussions", ""]
        lines += [f"- {d['title']} ({d.get('forum') or ''}) {d['url']}" for d in page.discussions[:5]]
    return "\n".join(lines)
