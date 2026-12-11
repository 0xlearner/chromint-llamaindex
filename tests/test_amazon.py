import gzip
import re
from pathlib import Path

import pytest

from chromint_llamaindex import sites
from chromint_llamaindex.sites import amazon

FIXTURES = Path(__file__).parent / "fixtures"


def page(name: str) -> str:
    return gzip.open(FIXTURES / f"{name}.html.gz", "rt").read()


@pytest.fixture(scope="module")
def us():
    return amazon.parse_product(page("amazon_B09XS7JWHH_us"), "https://www.amazon.com/dp/B09XS7JWHH")


def test_is_product_url():
    assert amazon.is_product_url("https://www.amazon.com/dp/B09XS7JWHH?th=1")
    assert amazon.is_product_url("https://www.amazon.com/Sony-WH-1000XM5/dp/B09XS7JWHH/ref=sr_1_1")
    assert not amazon.is_product_url("https://www.amazon.com/product-reviews/B09XS7JWHH")
    assert not amazon.is_product_url("https://www.amazon.co.uk/dp/B09XS7JWHH")


def test_price_and_ratings(us):
    assert (us.asin, us.brand, us.price, us.currency) == ("B09XS7JWHH", "Sony", 197.99, "$")
    assert us.title.startswith("Sony WH-1000XM5")
    assert (us.rating, us.rating_count) == (4.2, 20496)
    assert us.stars == {5: 69, 4: 10, 3: 6, 2: 4, 1: 11}
    assert us.bought_past_month == "1K+ bought in past month"


def test_customers_say_and_aspects(us):
    assert us.customers_say.startswith("Customers find these headphones")
    by_name = {a.name: a for a in us.aspects}
    assert list(by_name)[:3] == ["Quality", "Sound quality", "Noise cancellation"]
    value = by_name["Value for money"]
    assert (value.sentiment, value.mentions, value.positive, value.negative) == ("mixed", 847, 357, 490)
    assert by_name["Durability"].sentiment == "negative"
    for a in us.aspects:
        assert a.summary and len(a.quotes) >= 3
        # no header leaked into a quote ('"Quality"1,298 positive424 negative...')
        assert not any(re.search(r"\d positive[\d,]+ negative", q) for q in a.quotes)


def test_second_product():
    p = amazon.parse_product(page("amazon_B0CCZ26B5V_us"))
    assert (p.asin, p.brand, p.price) == ("B0CCZ26B5V", "Bose", 169.0)
    assert (p.rating, p.rating_count) == (4.5, 23346) and sum(p.stars.values()) == 100
    assert {a.name for a in p.aspects} >= {"Battery life", "Value for money"}


#: A product page outside Amazon's delivery area: no buy-box price.
NOT_DELIVERED = """<html><body>
<span id="glow-ingress-line2">Canada</span>
<span id="productTitle"> Example Headphones </span>
<div id="availability">This item cannot be shipped to your selected delivery location.</div>
<span id="acrPopover" title="4.1 out of 5 stars">4.1</span>
<span id="acrCustomerReviewText">(1,234)</span>
</body></html>"""


def test_price_hidden_outside_delivery_area():
    p = amazon.parse_product(NOT_DELIVERED, "https://www.amazon.com/dp/B000000000")
    assert (p.asin, p.price, p.deliver_to) == ("B000000000", None, "Canada")
    assert (p.rating, p.rating_count, p.aspects) == (4.1, 1234, [])
    assert "Price: not shown (delivery location: Canada)" in amazon.to_markdown(p)
    assert amazon.metadata(p)["deliver_to"] == "Canada"
    assert p.stock_status == "unknown"  # can't ship here says nothing about stock


def test_stock_and_condition(us):
    sony = amazon.parse_product(page("amazon_B09XS7JWHH_us"), "https://www.amazon.com/dp/B09XS7JWHH")
    assert (sony.stock_status, sony.stock_left, sony.condition) == ("in_stock", 2, "used")
    # Bose leaves #availability empty: the Add to Cart button says it's for sale.
    bose = amazon.parse_product(page("amazon_B0CCZ26B5V_us"), "https://www.amazon.com/dp/B0CCZ26B5V")
    assert (bose.availability, bose.stock_status, bose.condition) == (None, "in_stock", "new")
    meta = amazon.metadata(sony)
    assert (meta["product_stock"], meta["product_stock_left"], meta["product_condition"]) == ("in_stock", 2, "used")
    gone = amazon.parse_product(
        '<span id="productTitle">X</span><div id="availability">Currently unavailable. We don\'t know when or if '
        "this item will be back in stock.</div>", "https://www.amazon.com/dp/B000000001")
    assert gone.stock_status == "out_of_stock"


def test_site_registry(us):
    text, meta = sites.parse("https://www.amazon.com/dp/B09XS7JWHH", page("amazon_B09XS7JWHH_us"))
    assert meta["parser"] == "amazon" and meta["product_price"] == 197.99
    assert meta["aspects_negative"] == "Durability" and "deliver_to" not in meta
    assert "| Value for money | mixed | 847 | 357 (42%) | 490 |" in text
    assert len(text) < 8_000  # compact enough to hand an agent whole
    assert sites.parse("https://example.com/", "<html></html>") is None


def test_no_featured_offer():
    page_ = '<span id="productTitle">X</span><div id="buybox">No featured offers available</div>'
    p = amazon.parse_product(page_, "https://www.amazon.com/dp/B000000002")
    assert (p.price, p.availability) == (None, "No featured offers available")
    assert "no featured offer" in amazon.to_markdown(p)


def test_landing_pages_go_to_the_product_page():
    assert amazon.product_page("https://www.amazon.com/clp/B098RKWHHZ") == "https://www.amazon.com/dp/B098RKWHHZ"
    assert amazon.product_page("https://www.amazon.com/clp/B098RKWHHZ?ref=x") == "https://www.amazon.com/dp/B098RKWHHZ"
    assert amazon.product_page("https://www.amazon.com/dp/B098RKWHHZ") is None  # already one
    assert amazon.product_page("https://www.amazon.com/s?k=switch") is None
    assert amazon.product_page("https://example.com/clp/B098RKWHHZ") is None
