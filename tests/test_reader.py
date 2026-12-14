import json

from llama_index.core.schema import MetadataMode

from chromint_llamaindex.extract import structured
from chromint_llamaindex.judge import Verdict
from chromint_llamaindex.ladder import Attempt, Fetched
from chromint_llamaindex.reader import ChromintWebReader

LD = {
    "@context": "https://schema.org",
    "@graph": [
        {"@type": "BreadcrumbList", "itemListElement": []},
        {
            "@type": ["Product"],
            "name": "Sony WH-1000XM5",
            "brand": {"@type": "Brand", "name": "Sony"},
            "gtin13": "4548736132597",
            "offers": {"@type": "AggregateOffer", "lowPrice": "1,298.00", "priceCurrency": "USD",
                       "availability": "https://schema.org/InStock"},
            "aggregateRating": {"@type": "AggregateRating", "ratingValue": "4.4", "reviewCount": 1520},
        },
    ],
}
PAGE = (
    "<html><head><title>Sony WH-1000XM5 | Shop</title>"
    f'<script type="application/ld+json">{json.dumps(LD)}</script>'
    '<script type="application/ld+json">{not json</script></head><body><p>Hi</p></body></html>'
)


def test_product_facts_from_json_ld():
    assert structured(PAGE).metadata() == {
        "product_name": "Sony WH-1000XM5",
        "product_brand": "Sony",
        "product_gtin": "4548736132597",
        "product_price": 1298.0,
        "product_currency": "USD",
        "product_stock": "in_stock",
        "product_rating": 4.4,
        "product_rating_count": 1520,
    }
    assert structured("<html><body>no data</body></html>") is None


class FakeLadder:
    def __init__(self, results):
        self.results, self.checked = results, []

    async def fetch(self, url, check=False):
        if check:
            self.checked.append(url)
        return self.results[url]

    async def aclose(self):
        pass


def fetched(url, ok, tier, kind, html=PAGE, markdown="# Sony WH-1000XM5\n\nGreat headphones."):
    v = Verdict(ok, kind, 0.97 if ok else 0.02, "decider", "P(content)=..")
    return Fetched(url, url, 200, html, markdown, "text/html", tier if ok else None, v,
                   [Attempt("http", 1.0, 403, Verdict(False, "access_denied", None, "heuristic")),
                    Attempt(tier, 2.5, 200, v)])


async def test_reader_documents():
    ok_url, wall_url = "https://shop.test/p/1", "https://shop.test/reviews/1"
    ladder = FakeLadder({
        ok_url: fetched(ok_url, True, "browser", "content"),
        wall_url: fetched(wall_url, False, "http", "login_wall"),
    })
    reader = ChromintWebReader(ladder=ladder)
    docs = await reader.aload_data([ok_url, wall_url, ok_url])
    assert [d.id_ for d in docs] == [ok_url, wall_url]  # duplicates fetched once

    good, wall = docs
    m = good.metadata
    assert (m["fetched_via"], m["blocked"], m["page_kind"]) == ("browser", False, "content")
    assert m["title"] == "Sony WH-1000XM5 | Shop" and m["product_price"] == 1298.0
    assert m["trace"] == "http:access_denied → browser:content(0.97)" and m["seconds"] == 3.5
    llm_view = good.get_content(metadata_mode=MetadataMode.LLM)
    assert "product_price: 1298.0" in llm_view and "trace" not in llm_view

    assert wall.metadata["blocked"] and wall.metadata["fetched_via"] == "blocked"
    assert wall.text.startswith(f"Could not read {wall_url}: got a sign-in page")
    assert "product_price" not in wall.metadata

    reader = ChromintWebReader(ladder=ladder, include_blocked=False)
    assert [d.id_ for d in await reader.aload_data([ok_url, wall_url])] == [ok_url]
    assert ladder.checked == []
    await reader.aload_data(ok_url, render=True)
    assert ladder.checked == [ok_url]
