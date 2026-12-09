"""One product across stores: find the stores, read each one's product page,
check it's the same product, and compare.

    async with Comparison(settings) as c:
        result = await c.run("Sony WH-1000XM5")      # or an ASIN or a URL
        print(result.to_markdown())

1. Pin down the product: an ASIN or URL is read first and becomes the
   reference (brand, model, identifiers); a name is used as given.
2. Discover stores with Brave ("<product>", "<product> price"): one
   candidate per site, in Brave's order, articles and forums left out.
3. Visit stores, at most `pages_per_store` pages each: the result page, then
   if needed the best-matching product link on it (from a search or
   category page, or to the right variant).
4. Match each product page to the reference: exact (GTIN/MPN), likely
   (brand and model number), different (dropped) or unsure (kept, flagged).
5. Extract with productpage.read_product and keep product pages as recipe
   samples for sites that needed the model.

Budgets cap pages, stores, browser launches, bytes and time; whatever was
read before a cap is hit is returned, with what was skipped and why.
robots.txt is obeyed, and sign-in, cart and account links are never followed.
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from lxml import html as lxml_html

from . import llm_extract, recipes, same
from .config import Settings
from .ladder import FetchLadder, Fetched
from .product import Product
from .productpage import read_product
from .recipes import Recipes
from .sites import amazon, brave
from .variant import Want


@dataclass
class Budget:
    max_stores: int = 8
    pages_per_store: int = 3
    #: Chrome launches for the whole run (the slow, heavy step).
    max_browser: int = 3
    #: Of those, kept for rendering pages whose price comes by JavaScript.
    render_reserve: int = 1
    max_bytes: int = 60 << 20
    seconds: float = 180.0

    @property
    def max_pages(self) -> int:
        return self.max_stores * self.pages_per_store


#: Sites that discuss products but don't sell them, or can't be read.
NOT_STORES = re.compile(
    r"(^|\.)(reddit|youtube|wikipedia|quora|facebook|instagram|tiktok|x|twitter|pinterest|medium|"
    r"rtings|soundguys|theverge|cnet|techradar|tomsguide|wired|pcmag|engadget|zdnet|whathifi|gizmodo|"
    r"lifehacker|ign|forbes|nytimes|consumerreports|camelcamelcamel|pricehistory|klarna|pangoly|"
    r"smartprix|google|bing|brave|slickdeals|dealnews)\.[a-z.]+$"
)
#: Links never followed.
NO_FOLLOW = re.compile(r"login|signin|sign-in|sign_in|register|account|/cart|checkout|basket|wishlist|"
                       r"/help|customer-service|javascript:|mailto:|tel:", re.I)  # fmt: skip
#: Paths that look like a single product's page.
PRODUCT_PATH = re.compile(r"/(dp|gp/product|ip|p|product|products|item|itm|shop/p|sku)/|\.p\?|/\d{6,}(\.html?)?$", re.I)


# ---- country ----------------------------------------------------------------

#: Countries a run can be for, with their currency.
CURRENCY = {
    "us": "USD", "ca": "CAD", "gb": "GBP", "ie": "EUR", "de": "EUR", "fr": "EUR", "it": "EUR",
    "es": "EUR", "nl": "EUR", "in": "INR", "pk": "PKR", "au": "AUD", "nz": "NZD", "ae": "AED",
    "za": "ZAR", "jp": "JPY", "sg": "SGD", "mx": "MXN", "br": "BRL",
}  # fmt: skip


def country_of_url(url: str) -> str | None:
    """The country a store URL is for, when the URL says: a country domain
    (".pk", ".co.uk") or a locale path ("/za/", "/en-gb/"). None for ".com"
    and the like."""
    parts = urlsplit(url)
    tld = (parts.hostname or "").rsplit(".", 1)[-1]
    tld = "gb" if tld == "uk" else tld
    if tld in CURRENCY:
        return tld
    first = parts.path.strip("/").split("/")[0].lower()
    if m := re.fullmatch(r"(?:[a-z]{2}[-_])?([a-z]{2})", first):
        code = "gb" if m.group(1) == "uk" else m.group(1)
        if code in CURRENCY and (len(first) > 2 or code != "us"):  # "/en-us/" or "/za/"
            return code
    return None


# ---- identity -------------------------------------------------------------


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


#: Letter-and-digit tokens that aren't model numbers: capacities and sizes
#: ("6qt", "128gb", "55in"), feature counts ("7in1"), ordinals ("2nd").
_NOT_MODEL = re.compile(r"\d+(?:\.\d+)?(?:gb|tb|mb|qt|quarts?|oz|ml|l|liters?|mah|in|inch|inches|mm|cm|w|v|hz|k|"
                        r"pack|pcs|pc|ft|lb|lbs|st|nd|rd|th)|\d+in\d+")


def model_tokens(text: str) -> set[str]:
    """Model-number-like tokens: letters and digits together ("WH-1000XM5",
    "V15", "3S"), squashed so "WH 1000XM5" and "wh1000xm5" agree."""
    tokens = set()
    for raw in re.findall(r"[A-Za-z0-9]+(?:[-/][A-Za-z0-9]+)*", text):
        t = _squash(raw)
        if re.search(r"\d", t) and re.search(r"[a-z]", t) and len(t) >= 2 and not _NOT_MODEL.fullmatch(t):
            tokens.add(t)
    return tokens


#: Words that make a different edition of a product ("QuietComfort Ultra").
EDITIONS = {"ultra", "pro", "max", "mini", "plus", "lite", "air", "slim", "xl", "se",
            "oled", "kids", "sport", "elite", "studio", "deluxe", "bundle",
            "mac", "business", "absolute", "extra", "submarine", "complete", "kit", "combo", "pack"}
#: "2nd generation", "Gen 3", "(3rd gen)": a generation number.
_GEN = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?[\s-]*gen(?:eration)?\b|\bgen(?:eration)?[\s-]*(\d{1,2})\b", re.I)


def _words(text: str) -> set[str]:
    """Words for name matching: "2nd" counts as "2"; "gen"/"generation" and
    marketing filler don't count."""
    text = re.sub(r"\b(\d{1,2})(st|nd|rd|th)\b", r"\1", text.lower())
    return {w for w in re.findall(r"[a-z0-9]+", text)
            if (len(w) > 2 or w.isdigit()) and w not in ("gen", "generation", "newest", "latest")}  # fmt: skip


def _edition_words(name: str, query: str) -> set[str]:
    """What makes `name` another edition than `query` asked for: edition words
    standing alone ("Ultra", not "Ultra-fast") and a generation number."""
    alone = set(re.findall(r"(?<![-\w])([a-z]+)(?![-\w])", name.lower()))
    extra = (alone & EDITIONS) - _words(query)
    q = _words(query)
    for m in _GEN.finditer(name):
        n = m.group(1) or m.group(2)
        if n not in q:
            extra.add(f"gen {n}")
    return extra


@dataclass
class Identity:
    query: str
    brand: str | None = None
    gtin: str | None = None
    mpn: str | None = None
    models: set[str] = field(default_factory=set)

    @classmethod
    def from_product(cls, query: str, p: Product | None) -> Identity:
        ident = cls(query, models=model_tokens(query))
        if p is not None:
            ident.brand, ident.gtin, ident.mpn = p.brand, p.gtin, p.mpn
            ident.models |= model_tokens(" ".join(x for x in (p.model or "", p.name or "") if x)) & (
                ident.models or model_tokens(p.model or p.name or ""))  # fmt: skip
        return ident

    def match(self, p: Product) -> tuple[str, str]:
        """(exact | likely | different | unsure, why)."""
        if self.gtin and p.gtin and self.gtin.lstrip("0") == p.gtin.lstrip("0"):
            return "exact", "same GTIN"
        if self.mpn and p.mpn and _squash(self.mpn) == _squash(p.mpn):
            return "exact", "same MPN"
        name = " ".join(x for x in (p.name, p.model, p.mpn) if x)
        if self.brand and p.brand and _squash(self.brand) not in _squash(p.brand) and _squash(p.brand) not in _squash(self.brand):
            return "different", f"brand {p.brand!r}"
        squashed = _squash(name)
        extra = _edition_words(name, self.query)
        if self.models:
            if all(m in squashed for m in self.models):
                if extra:
                    return "unsure", f"name adds {', '.join(sorted(extra))}"
                return "likely", "model " + ", ".join(sorted(self.models))
            theirs = model_tokens(name)
            if theirs and not theirs & self.models:
                return "different", "model " + ", ".join(sorted(theirs)[:3])
            return "unsure", "model number not on the page"
        want, theirs = _words(self.query), _words(name)
        share = len(want & theirs) / len(want) if want else 0
        if share >= 0.8 and extra:
            return "unsure", f"name adds {', '.join(sorted(extra))}"
        return ("likely", "name matches") if share >= 0.8 else ("unsure", f"name shares {share:.0%} of the query")


# ---- results --------------------------------------------------------------


@dataclass
class StoreRow:
    store: str
    host: str
    brave_position: int | None
    url: str
    page_type: str = "unknown"
    match: str = "unsure"
    why: str = ""
    product: Product | None = None
    via: str = ""
    pages: int = 0
    note: str = ""
    brave_price: float | None = None
    #: Is this the wanted variant? yes | no | unknown (the page doesn't say).
    variant: str = "yes"
    variant_why: str = ""
    #: The store's reviews page, when it added star counts or review lines.
    reviews_url: str | None = None


@dataclass
class Result:
    query: str
    identity: Identity
    rows: list[StoreRow] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    used: dict[str, Any] = field(default_factory=dict)
    proposals: list[str] = field(default_factory=list)
    country: str = "us"
    want: Want | None = None

    def offers(self) -> list[StoreRow]:
        """Rows that are the product, with a price."""
        return [r for r in self.rows if r.match in ("exact", "likely") and r.product and r.product.price is not None]

    def currency(self) -> str | None:
        """The currency prices are compared in: the most common among the
        matched offers (USD on a tie). Offers in others aren't compared."""
        counts: dict[str, int] = {}
        for r in self.offers():
            c = r.product.currency or "USD"
            counts[c] = counts.get(c, 0) + 1
        return max(counts, key=lambda c: (counts[c], c == "USD")) if counts else None

    def cheapest(self) -> StoreRow | None:
        cur = self.currency()
        good = [r for r in self.offers() if (r.product.condition in (None, "new"))
                and r.product.stock != "out_of_stock" and (r.product.currency or "USD") == cur
                and r.variant != "no"]  # fmt: skip
        # The wanted variant, confirmed; else one whose page doesn't say (flagged).
        sure = [r for r in good if r.variant == "yes"]
        pool = sure or good
        return min(pool, key=lambda r: r.product.price) if pool else None

    def cheaper_elsewhere(self, best: StoreRow | None) -> StoreRow | None:
        """A matched store whose lowest offer from any seller undercuts the
        cheapest main offer (it may be used or from a marketplace seller)."""
        cur = self.currency()
        rows = [r for r in self.offers() if r.product.best_offer_price is not None
                and (r.product.currency or "USD") == cur and r.variant != "no"]  # fmt: skip
        low = min(rows, key=lambda r: r.product.best_offer_price, default=None)
        if low and (best is None or low.product.best_offer_price < best.product.price):
            return low
        return None

    def to_markdown(self) -> str:
        lines = [f"# {self.query}: prices across stores", ""]
        ident = self.identity
        known = [f"brand {ident.brand}" if ident.brand else "", f"GTIN {ident.gtin}" if ident.gtin else "",
                 f"MPN {ident.mpn}" if ident.mpn else "", "model " + ", ".join(sorted(ident.models)) if ident.models else ""]  # fmt: skip
        lines.append(f"Stores for: {self.country.upper()} ({CURRENCY.get(self.country, '?')}). "
                     "Matched on: " + (", ".join(k for k in known if k) or "the name only") + ". "
                     f"Variant wanted: {self.want.describe() if self.want else 'any'}.")
        lines += ["", "| Store | Brave # | Match | Variant | Price | Condition | Stock | Rating | Seller | Any seller | Read from | Page |",
                  "|---|---|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
        marks = {"yes": "", "no": " ✗", "unknown": " ?"}
        order = {"exact": 0, "likely": 1, "unsure": 2, "different": 3}
        for r in sorted((r for r in self.rows if r.product), key=lambda r: (order.get(r.match, 4), r.product.price if r.product and r.product.price else 1e12)):
            p = r.product
            cur = "$" if not p or p.currency in (None, "USD") else f"{p.currency} "
            price = f"{cur}{p.price:,.2f}" if p and p.price is not None else "not on page"
            stock_ = (p.stock or "") + (f" ({p.stock_left} left)" if p and p.stock_left else "") if p else ""
            rating = f"{p.rating}★ ({p.rating_count:,})" if p and p.rating and p.rating_count else (
                f"{p.rating}★" if p and p.rating else "")  # fmt: skip
            src = ", ".join(sorted(set(p.sources.get(k, "") for k in ("name", "price") if p.sources.get(k)))) if p else ""
            shown = " · ".join(x for x in (p.color, p.capacity, p.size) if x) if p else ""
            var = (shown or "-") + (marks[r.variant] if self.want and self.want.any() else "")
            lines.append(
                f"| {r.store} | {r.brave_position or '-'} | {r.match} ({r.why}) | {var} | {price} | {p.condition or '' if p else ''} "
                f"| {stock_} | {rating} | {(p.seller or '') if p else ''} | {_any_seller(p, cur)} | {src} | {r.url} |"
            )
        best = self.cheapest()
        if best:
            which = f" {self.want.describe()}" if self.want and self.want.any() else ""
            caveat = " (the page doesn't show its variant)" if best.variant == "unknown" else ""
            lines += ["", f"Cheapest new{which}, not out of stock, matched: **{best.store}** at "
                          f"{best.product.price:,.2f} {best.product.currency or 'USD'}{caveat}."]  # fmt: skip
        reviewed = [r for r in self.offers() if r.product.stars or r.product.review_snippets]
        if reviewed:
            lines += ["", "Ratings and reviews at each store:"]
            for r in reviewed:
                p = r.product
                stars = " · ".join(f"{s}★ {v}%" for s, v in p.stars.items()) if p.stars else ""
                quotes = " ".join(f'"{q[:140]}"' for q in p.review_snippets[:2])
                where = f" (from its reviews page {r.reviews_url})" if r.reviews_url else ""
                lines.append(f"- {r.store}: " + " ".join(x for x in (stars, quotes) if x) + where)
        cheaper = self.cheaper_elsewhere(best)
        if cheaper:
            r = cheaper
            p = r.product
            what = ", ".join(x for x in (f"{p.offer_count} offers" if p.offer_count else "", p.best_offer_note) if x)
            lines.append(f"From any seller: **{r.store}** lists offers from {p.best_offer_price:,.2f} "
                         f"{p.currency or 'USD'}{f' ({what})' if what else ''}, below the cheapest main offer; "
                         f"check the seller and condition there.")  # fmt: skip
        wrong = [f"- {r.store}: {r.variant_why}" for r in self.offers() if r.variant == "no"]
        if wrong:
            lines += ["", "Other variants (not compared):", *wrong]
        others = sorted({r.product.currency for r in self.offers() if (r.product.currency or "USD") != self.currency()})
        if others:
            lines.append(f"Prices in {', '.join(o or '?' for o in others)} aren't compared with "
                         f"{self.currency()} (no conversion); searching from another country mixes stores.")  # fmt: skip
        notes = [f"- {r.store}: {r.note}" for r in self.rows if r.note and r.product]
        if notes:
            lines += ["", "Notes:", *notes]
        def why(r: StoreRow) -> str:
            if r.note:
                return r.note
            if r.page_type == "product":
                return "a product page with no name or price in its HTML (filled in by JavaScript?)"
            return f"{'an' if r.page_type[:1] in 'aeiou' else 'a'} {r.page_type} page"

        unread = [(r.store, why(r)) for r in self.rows if not r.product]
        if unread or self.skipped:
            lines += ["", "Not compared:", *[f"- {s}: {why}" for s, why in (unread + self.skipped)[:15]]]
        u = self.used
        lines += ["", f"Used: {u.get('pages', 0)} pages, {u.get('browser', 0)} browser visits, "
                      f"{u.get('bytes', 0) / 1e6:.1f} MB, {u.get('seconds', 0):.0f} s, "
                      f"{u.get('model_reads', 0)} model reads, {u.get('decider', 0)} match decisions."]  # fmt: skip
        if u.get("stopped"):
            lines.append(f"Stopped early: {u['stopped']}.")
        if self.proposals:
            lines.append("New recipe proposals to review: " + ", ".join(self.proposals)
                         + " (python -m chromint_llamaindex.recipes review HOST).")  # fmt: skip
        return "\n".join(lines)

    def metadata(self) -> dict[str, Any]:
        best = self.cheapest()
        m: dict[str, Any] = {
            "compare_query": self.query, "stores_compared": len(self.offers()),
            "stores_visited": len(self.rows), "pages_read": self.used.get("pages"),
        }  # fmt: skip
        if best:
            m |= {"cheapest_store": best.store, "cheapest_price": best.product.price,
                  "cheapest_currency": best.product.currency, "cheapest_url": best.url}  # fmt: skip
        return {k: v for k, v in m.items() if v is not None}


# ---- the run --------------------------------------------------------------


class _Stop(Exception):
    pass


class Comparison:
    def __init__(
        self,
        settings: Settings | None = None,
        budget: Budget | None = None,
        *,
        ladder: FetchLadder | None = None,
        use_model: bool = True,
        save_samples: bool = True,
        country: str = "us",
        use_decider: bool = True,
    ) -> None:
        if country not in CURRENCY:
            raise ValueError(f"unknown country {country!r}; one of {', '.join(CURRENCY)}")
        self.country = country
        self.settings = settings or Settings()
        #: Ask System One about unsure matches (needs CODIV_API_KEY).
        self.use_decider = use_decider and bool(self.settings.codiv_api_key) and self.settings.judge_mode != "heuristic"
        self._decider_http: httpx.AsyncClient | None = None
        self.budget = budget or Budget()
        self.ladder = ladder or FetchLadder(self.settings)
        self._own_ladder = ladder is None
        self.use_model = use_model
        self.save_samples = save_samples
        self.recipes = Recipes()
        self._robots: dict[str, RobotFileParser | None] = {}
        self._robots_locks: dict[str, asyncio.Lock] = {}

    async def __aenter__(self) -> Comparison:
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._own_ladder:
            await self.ladder.aclose()

    # -- budget --
    def _start(self) -> None:
        self.used: dict[str, Any] = {"pages": 0, "bytes": 0, "browser": 0, "model_reads": 0}
        self._deadline = time.monotonic() + self.budget.seconds
        self.ladder.browser_budget = self.budget.max_browser
        self.ladder.browser_reserve = min(self.budget.render_reserve, self.budget.max_browser)
        self._want = Want("")

    def _take_page(self) -> None:
        if self.used["pages"] >= self.budget.max_pages:
            raise _Stop(f"page budget ({self.budget.max_pages}) used up")
        if self.used["bytes"] >= self.budget.max_bytes:
            raise _Stop(f"byte budget ({self.budget.max_bytes >> 20} MB) used up")
        if time.monotonic() >= self._deadline:
            raise _Stop(f"time budget ({self.budget.seconds:.0f} s) used up")
        self.used["pages"] += 1

    async def _fetch(self, url: str) -> Fetched | None:
        self._take_page()
        if not await self._allowed(url):
            return None
        f = await self.ladder.fetch(url)
        self.used["bytes"] += len(f.html)
        self.used["browser"] += sum(1 for a in f.attempts if a.tier == "browser" and not a.error)
        return f

    async def _allowed(self, url: str) -> bool:
        host = urlsplit(url).hostname or ""
        async with self._robots_locks.setdefault(host, asyncio.Lock()):
            if host not in self._robots:
                rp: RobotFileParser | None = None
                try:
                    client = await self.ladder._http_client()
                    r = await client.get(f"https://{host}/robots.txt")
                    if r.status == 200 and "html" not in (r.header("content-type") or ""):
                        rp = RobotFileParser()
                        rp.parse(r.text().splitlines())
                except Exception:
                    rp = None  # unreadable robots.txt: allowed
                self._robots[host] = rp
        rp = self._robots[host]
        return rp is None or rp.can_fetch("*", url)

    # -- steps --
    async def run(
        self, product: str, *, color: str | None = None, size: str | None = None, capacity: str | None = None
    ) -> Result:
        """Compare `product` (a name, ASIN or URL). A variant comes from the
        name's own words ("... 6 quart black") or from color/size/capacity."""
        self._start()
        start = time.monotonic()
        llm = llm_extract.client() if self.use_model else None
        try:
            ref, ref_row = await self._reference(product, llm)
            query = _search_name(product, ref)
            want = Want.from_query(query, color=color, size=size, capacity=capacity)
            self._want = want
            ident = Identity.from_product(want.base, ref)
            result = Result(query, ident, country=self.country, want=want)
            if ref_row is not None:
                ref_row.match, ref_row.why = "exact", "the product you gave"
                result.rows.append(ref_row)
            candidates = await self._discover(query, result)
            seen_hosts = {r.host for r in result.rows}
            queue = [c for c in candidates if c.host not in seen_hosts]
            gate = asyncio.Semaphore(4)

            async def visit(row: StoreRow) -> None:
                async with gate:
                    if len([r for r in result.rows if r.product]) >= self.budget.max_stores:
                        result.skipped.append((row.store, "enough stores compared"))
                        return
                    try:
                        await self._visit(row, ident, llm)
                    except _Stop as stop:
                        result.used_stop = str(stop)  # type: ignore[attr-defined]
                        result.skipped.append((row.store, str(stop)))
                        return
                    result.rows.append(row)

            remaining = max(1.0, self._deadline - time.monotonic())
            try:
                await asyncio.wait_for(asyncio.gather(*(visit(r) for r in queue[: self.budget.max_stores * 2])), remaining)
            except asyncio.TimeoutError:
                result.used_stop = f"time budget ({self.budget.seconds:.0f} s) used up"  # type: ignore[attr-defined]
            done = {r.host for r in result.rows} | {s for s, _ in result.skipped}
            result.skipped += [(c.store, "not visited") for c in queue if c.host not in done and c.store not in done]
        finally:
            if llm is not None:
                await llm.aclose()
            if self._decider_http is not None:
                await self._decider_http.aclose()
                self._decider_http = None
        self.used["seconds"] = time.monotonic() - start
        if getattr(result, "used_stop", None):
            self.used["stopped"] = result.used_stop  # type: ignore[attr-defined]
        result.used = self.used
        if self.save_samples:
            result.proposals = recipes.propose_ready(approved=self.recipes)
        return result

    async def _reference(self, product: str, llm: Any) -> tuple[Product | None, StoreRow | None]:
        url = _as_url(product)
        if url is None:
            return None, None
        host = urlsplit(url).hostname or ""
        row = StoreRow(_store_name(host), host, None, url)
        await self._visit(row, None, llm)
        return row.product, row

    async def _discover(self, query: str, result: Result) -> list[StoreRow]:
        search = brave.BraveSearch(country=self.country, proxy=self.settings.proxy, os=self.settings.os)
        by_host: dict[str, StoreRow] = {}
        for q in (query, f"{query} price"):
            try:
                page = await search.search(q)
            except brave.BraveBlocked as exc:
                result.skipped.append((f"Brave search {q!r}", str(exc)))
                continue
            for r in page.results:
                host = r.host or urlsplit(r.url or "").hostname or ""
                if not r.url or not host or NOT_STORES.search(host) or r.subtype in ("article", "faq", "video"):
                    continue
                elsewhere = country_of_url(r.url)
                if elsewhere not in (None, self.country):
                    name = r.site or _store_name(host)
                    if all(s != name for s, _ in result.skipped):
                        result.skipped.append((name, f"a store for another country ({elsewhere.upper()})"))
                    continue
                if host not in by_host:
                    row = StoreRow(r.site or _store_name(host), host, r.position, r.url)
                    row.brave_price = r.product.price if r.product else None
                    by_host[host] = row
        return sorted(by_host.values(), key=lambda r: r.brave_position or 99)

    async def _render(self, url: str, llm: Any) -> tuple[Fetched, Product, dict[str, Any]] | None:
        """The page again, rendered in the browser; kept only if that reads a price."""
        try:
            self._take_page()
        except _Stop:
            return None
        f = await self.ladder.render(url, until=PRICE_TEXT)
        self.used["bytes"] += len(f.html)
        if not any(a.tier == "browser" and not a.error for a in f.attempts):
            return None
        self.used["browser"] += 1
        if not f.ok:
            return None
        kind, product, notes = await read_product(f.final_url, f.html, recipes=self.recipes, llm=llm)
        if kind != "product" or product is None or product.price is None:
            return None
        product.sources["price"] = f"{product.sources.get('price', '?')} (rendered)"
        return f, product, notes

    async def _decide(self, row: StoreRow, ident: Identity) -> None:
        """Let System One settle a match the rules left unsure."""
        if self._decider_http is None:
            self._decider_http = httpx.AsyncClient(timeout=self.settings.decider_timeout)
        try:
            d = await same.decide(self._want.base or ident.query, row.product, self.settings, self._decider_http,
                                  may_promote=not row.why.startswith("name adds"))
        except (httpx.HTTPError, KeyError, ValueError):
            return  # the rules' "unsure" stands
        self.used["decider"] = self.used.get("decider", 0) + 1
        row.match, row.why = d.verdict, f"{row.why}; {d.why}"

    async def _reviews(self, row: StoreRow, page: str, url: str, llm: Any, tried: set[str]) -> None:
        """Within the store's page budget, read its public reviews page for
        what the product page lacked (star breakdown, review lines)."""
        p = row.product
        if (p is None or llm is None or amazon.is_product_url(url) or row.pages >= self.budget.pages_per_store
                or (p.stars and p.review_snippets)):  # fmt: skip
            return
        link = _review_link(page, url, tried)
        if link is None:
            return
        tried.add(link)
        try:
            f = await self._fetch(link)
        except _Stop:
            return
        row.pages += 1
        if f is None or not f.ok:
            return
        got = await llm_extract.extract(f.html, f.final_url, llm)
        self.used["model_reads"] += 1
        if got is None:
            return
        read = got[1]
        before = (bool(p.stars), len(p.review_snippets))
        for name in ("stars", "review_snippets"):
            if not getattr(p, name) and getattr(read, name):
                setattr(p, name, getattr(read, name))
                p.sources[name] = "reviews page"
        for name in ("rating", "rating_count"):
            if getattr(p, name) is None and getattr(read, name) is not None:
                setattr(p, name, getattr(read, name))
                p.sources[name] = "reviews page"
        if (bool(p.stars), len(p.review_snippets)) != before:
            row.reviews_url = f.final_url

    async def _visit(self, row: StoreRow, ident: Identity | None, llm: Any) -> None:
        url, tried = row.url, set()
        for _ in range(self.budget.pages_per_store):
            tried.add(url)
            f = await self._fetch(url)
            row.pages += 1
            if f is None:
                row.note = "robots.txt disallows it"
                return
            row.via = f.tier or "blocked"
            if not f.ok:
                row.page_type = f.verdict.page_kind if f.verdict else "error"
                errors = [a.error for a in f.attempts if a.error and a.error != "browser budget used up"]
                if f.verdict is None and errors:
                    row.note = f"connection failed ({errors[0][:90]})"
                else:
                    row.note = f"couldn't read it ({row.page_type}; {f.trace()})"
                return
            page_type, product, notes = await read_product(
                f.final_url, f.html, recipes=self.recipes, llm=llm)  # fmt: skip
            self.used["model_reads"] += notes["asked_model"]
            if notes.get("stale_recipe"):
                row.note = f"recipe stale (missed {', '.join(notes['stale_recipe'])})"
            if (page_type == "product" and (product is None or product.price is None) and f.tier != "browser"
                    and (self.ladder.browser_budget or 0) > 0):  # fmt: skip
                # The price may be filled in by JavaScript: render the page.
                rendered = await self._render(f.final_url, llm)
                if rendered is not None:
                    f, product, extra = rendered
                    self.used["model_reads"] += extra["asked_model"]
                    row.pages += 1
                    row.via = "browser (price by JavaScript)"
            row.url, row.page_type = f.final_url, page_type
            if page_type == "product" and product is not None and product.price is None and product.stock in (None, "unknown"):
                row.note = "a product page with no price or stock on it"
                product = None
            want = CURRENCY[self.country]
            if page_type == "product" and product is not None and product.currency not in (None, want):
                row.note = f"priced in {product.currency}: a store for another country than {self.country.upper()}"
                return
            if page_type == "product" and product is not None:
                row.product, row.note = product, ""
                row.match, row.why = ident.match(product) if ident else ("exact", "reference")
                if row.match == "unsure" and self.use_decider:
                    await self._decide(row, ident)
                if self.save_samples and any(product.sources.get(k) == "llm" for k in ("name", "price")):
                    recipes.save_sample(f.final_url, f.html, product, page_type)
                if row.match in ("exact", "likely"):
                    row.variant, row.variant_why = self._want.check(product) if ident else ("yes", "")
                    if row.variant != "no":
                        await self._reviews(row, f.html, f.final_url, llm, tried)
                        return
            # A listing, or the wrong product/variant: try the best link on the page.
            want = self._want if ident and self._want.any() else None
            nxt = _best_link(f.html, f.final_url, ident, tried, want) if ident else None
            if nxt is None:
                if page_type not in ("product",):
                    article = "an" if page_type[:1] in "aeiou" else "a"
                    row.note = row.note or f"{article} {page_type} page with no link to the product"
                return
            url = nxt


REVIEW_LINK = re.compile(r"review|rating", re.I)
#: A price in a page's visible text: what a JavaScript-filled page is awaited for.
PRICE_TEXT = re.compile(r"(?:[$£€¥₹]|USD|EUR|GBP|Rs\.?|PKR)\s?\d[\d,]*(?:\.\d{2})?")


def _review_link(page: str, base: str, tried: set[str]) -> str | None:
    """The store's own reviews page for this product: a same-site link that
    says reviews in its text or path; not an on-page anchor or a sign-in."""
    try:
        root = lxml_html.document_fromstring(page)
    except Exception:
        return None
    host, here = urlsplit(base).hostname, base.split("#")[0]
    # This product's reviews, not the store's ("/review/customer/"): the link
    # must share a piece of the product page's path ("/v15/" -> "/v15/reviews").
    generic = {"product", "products", "shop", "item", "items", "www", "html", "reviews", "review", "ratings"}
    mine = {t for t in re.split(r"[/_.-]+", urlsplit(base).path.lower()) if len(t) >= 3 and t not in generic}
    best: tuple[int, str] | None = None
    for a in root.xpath("//a[@href]"):
        raw = a.get("href") or ""
        if raw.startswith("#"):
            continue
        href = urljoin(base, raw).split("#")[0]
        parts = urlsplit(href)
        if parts.hostname != host or href == here or href in tried or NO_FOLLOW.search(href):
            continue
        if re.search(r"write|submit|create|add-review|helpful|report", href + a.text_content(), re.I):
            continue  # writing or voting on reviews, not reading them
        if not mine & set(re.split(r"[/_.-]+", parts.path.lower())):
            continue
        text = " ".join(a.text_content().split())
        score = 2 * bool(REVIEW_LINK.search(parts.path)) + bool(REVIEW_LINK.search(text))
        if score and (best is None or score > best[0]):
            best = (score, href)
    return best[1] if best and best[0] >= 2 else None


def _any_seller(p: Product | None, cur: str) -> str:
    """'from $169.00 (41 offers, new & used)' for the lowest offer from anyone."""
    if p is None or p.best_offer_price is None:
        return ""
    if p.price is not None and p.best_offer_price >= p.price:
        return ""  # the main offer is already the lowest
    count = f"{p.offer_count} offer{'s' if p.offer_count != 1 else ''}" if p.offer_count else ""
    extra = ", ".join(x for x in (count, p.best_offer_note) if x)
    return f"from {cur}{p.best_offer_price:,.2f}" + (f" ({extra})" if extra else "")


def _as_url(product: str) -> str | None:
    s = product.strip()
    if re.fullmatch(r"B0[A-Z0-9]{8}", s):
        return f"https://www.amazon.com/dp/{s}"
    return s if s.startswith(("http://", "https://")) else None


def _search_name(given: str, ref: Product | None) -> str:
    if _as_url(given) is None or ref is None or not ref.name:
        return given.strip()
    # A store title is too long for a search: up to its first separator
    # ("Bose QuietComfort Headphones, Wireless ..." -> "Bose QuietComfort Headphones").
    head = re.split(r"\s[-|–—:(]\s?|,|\(|\|", ref.name)[0]
    name = " ".join(head.split()[:6])
    if ref.brand and ref.brand.lower() not in name.lower():
        name = f"{ref.brand} {name}"
    return name


def _store_name(host: str) -> str:
    parts = host.removeprefix("www.").split(".")
    return parts[0].capitalize() if parts else host


def _best_link(
    page: str, base: str, ident: Identity | None, tried: set[str], want: Want | None = None
) -> str | None:
    """The same-site link most likely to be the product's page (naming its
    model), and, when a variant is wanted, naming that variant too."""
    if ident is None:
        return None
    try:
        root = lxml_html.document_fromstring(page)
    except Exception:
        return None
    host = urlsplit(base).hostname
    want_words = _words(ident.query)
    best: tuple[float, str] | None = None
    for a in root.xpath("//a[@href]"):
        href = urljoin(base, a.get("href"))
        parts = urlsplit(href)
        if parts.hostname != host or NO_FOLLOW.search(href) or href.split("#")[0] in tried:
            continue
        text = " ".join((a.text_content() + " " + (a.get("title") or "") + " " + (a.get("aria-label") or "")).split())
        squashed = _squash(text + " " + parts.path)
        score = 3.0 * sum(m in squashed for m in ident.models)
        score += len(want_words & _words(text + " " + parts.path.replace("-", " "))) / max(1, len(want_words))
        score += 0.5 if PRODUCT_PATH.search(parts.path) else 0
        if ident.models and not any(m in squashed for m in ident.models):
            continue  # must name the model when we know it
        if want is not None:
            hits = sum(_squash(w) in squashed for w in want.words())
            if not hits:
                continue  # looking for a variant: the link must name it
            score += 2.0 * hits
        if score >= 1.3 and (best is None or score > best[0]):
            best = (score, href.split("#")[0])
    return best[1] if best else None
