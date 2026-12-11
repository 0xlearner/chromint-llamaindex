import gzip
import json
from pathlib import Path

import pytest

from chromint_llamaindex.sites import brave

FIXTURE = Path(__file__).parent / "fixtures" / "brave_data_price.json.gz"


def test_unflatten():
    flat = [{"a": 1, "b": 2, "c": -1}, "x", [3, 3], {"n": 4}, 5]
    assert brave.unflatten(flat) == {"a": "x", "b": [{"n": 5}, {"n": 5}], "c": None}
    typed = [{"d": 1, "s": 2}, ["Date", "2026-01-01T00:00:00Z"], ["Set", 3], "k"]
    assert brave.unflatten(typed) == {"d": "2026-01-01T00:00:00Z", "s": ["k"]}


@pytest.fixture(scope="module")
def page():
    doc = json.loads(gzip.open(FIXTURE, "rt").read())
    return brave.parse_page("sony wh-1000xm5 price", brave.page_node(doc))


def test_results_and_products(page):
    assert page.country == "us" and len(page.results) == 20
    first = page.results[0]
    assert (first.site, first.host, first.subtype) == ("Best Buy", "www.bestbuy.com", "product")
    assert first.go.startswith("/go/v1/")  # cloaked, but the product data has the real URL
    assert first.url.startswith("https://www.bestbuy.com/product/")
    p = first.product
    assert (p.price, p.currency, p.price_min, p.price_max) == (245.99, "USD", 245.99, 254.97)
    assert (p.rating, p.review_count) == (4.6, 6881)
    assert "<strong>" not in first.description
    kinds = {r.subtype for r in page.results}
    assert {"product", "article", "generic"} <= kinds
    costco = next(r for r in page.results if r.site == "Costco")
    assert costco.product.price == 162.97


def test_store_ranking(page):
    stores = page.stores()
    assert [(s.store, s.store_rank, s.position) for s in stores] == [
        ("Best Buy", 1, 1), ("Sony", 2, 2), ("Smartprix", 3, 8), ("Costco", 4, 15)]
    assert stores[1].positions == [2, 4, 11]
    assert page.to_dict()["stores"][0]["store"] == "Best Buy"


def test_offer_stock():
    p = brave._product({"name": "X", "price": "10", "offers": [
        {"price": "10", "priceCurrency": "USD", "availability": "https://schema.org/OutOfStock"}]})
    assert p.stock == "out_of_stock"
    assert brave._product({"name": "X", "price": "10", "offers": []}).stock is None


def test_markdown(page):
    md = brave.to_markdown(page)
    assert "| 1 | 1 | Best Buy | $245.99 | $245.99–$254.97 | not stated | 4.6★ (6,881) |" in md
    assert "| 2 | 2, 4, 11 | Sony | $198.00 |" in md
    assert "| 4 | 15 | Costco | $162.97 |" in md
    assert "Cheapest: Costco at $162.97 (result #15)." in md
    assert "[article]" in md and len(md) < 12_000


class FakeResponse:
    def __init__(self, status, content_type, body):
        self.status, self._type, self._body = status, content_type, body

    def header(self, name):
        return self._type

    def text(self):
        return self._body


def test_blocked_responses():
    with pytest.raises(brave.BraveBlocked, match="proof-of-work"):
        brave._check(FakeResponse(429, "text/html", '{"hash_function_params": 1}'))
    with pytest.raises(brave.BraveBlocked, match="Request refused"):
        brave._check(FakeResponse(429, "text/html", "<h1>Request refused</h1>"))
    with pytest.raises(brave.BraveBlocked, match="expected JSON"):
        brave._check(FakeResponse(200, "text/html", "<html>captcha</html>"))
    brave._check(FakeResponse(200, "application/json", "{}"))


def test_search_urls():
    url = "https://search.brave.com/search?q=sony+wh-1000xm5+price&source=web"
    assert brave.is_search_url(url) and brave.query_of(url) == "sony wh-1000xm5 price"
    assert not brave.is_search_url("https://search.brave.com/images?q=x")
