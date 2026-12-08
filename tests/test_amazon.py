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


def test_price_hidden_outside_delivery_area():
    p = amazon.parse_product(page("amazon_B0CCZ26B5V"))
    assert p.price is None and p.deliver_to == "Pakistan"
    assert p.rating == 4.5 and sum(p.stars.values()) == 100 and len(p.aspects) == 8
    md = amazon.to_markdown(p)
    assert "Price: not shown (delivery location: Pakistan)" in md
    assert amazon.metadata(p)["deliver_to"] == "Pakistan"


def test_site_registry(us):
    text, meta = sites.parse("https://www.amazon.com/dp/B09XS7JWHH", page("amazon_B09XS7JWHH_us"))
    assert meta["parser"] == "amazon" and meta["product_price"] == 197.99
    assert meta["aspects_negative"] == "Durability" and "deliver_to" not in meta
    assert "| Value for money | mixed | 847 | 357 (42%) | 490 |" in text
    assert len(text) < 8_000  # compact enough to hand an agent whole
    assert sites.parse("https://example.com/", "<html></html>") is None
