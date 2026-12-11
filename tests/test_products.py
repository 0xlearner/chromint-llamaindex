import json
import dataclasses

from chromint_llamaindex import llm_extract, recipes
from chromint_llamaindex.compare import Identity, _best_link, model_tokens
from chromint_llamaindex.extract import structured
from chromint_llamaindex.product import Product
from chromint_llamaindex.productpage import read_offline


# ---- grounding ----

PAGE_TEXT = ("Acme X200 Wireless Headphones by Acme. Now $1,299.99 Was $1,499.00. Only 3 left in stock. "
             "Refurbished. 4.6 out of 5 stars, 12.3K ratings. Battery lasts 30 hours.")


def test_grounding_keeps_what_the_page_shows():
    raw = {"page_type": "product", "name": "Acme X200 Wireless Headphones", "brand": "Acme",
           "price": "$1,299.99", "list_price": "$1,499.00", "currency": "USD", "stock_text": "Only 3 left in stock",
           "condition_text": "Refurbished", "rating": "4.6", "rating_count": "12.3K",
           "features": ["Battery lasts 30 hours"]}
    kind, p = llm_extract.ground(raw, PAGE_TEXT, "u")
    assert kind == "product"
    assert (p.price, p.list_price, p.rating, p.rating_count) == (1299.99, 1499.0, 4.6, 12300)
    assert (p.stock, p.stock_left, p.condition) == ("in_stock", 3, "refurbished")
    assert p.sources["price"] == "llm" and p.features == ["Battery lasts 30 hours"]


def test_grounding_drops_what_it_made_up():
    raw = {"page_type": "product", "name": "Acme Z9 Pro Max", "price": "$999.00", "gtin": "0123456789012",
           "rating": "9.5", "stock_text": "In stock at 40 stores", "review_snippets": ["Best purchase ever!"]}
    _, p = llm_extract.ground(raw, PAGE_TEXT, "u")
    assert (p.name, p.price, p.gtin, p.rating, p.stock) == (None, None, None, None, None)
    assert p.review_snippets == [] and "price" not in p.sources


# ---- structured data ----

LD_PAGE = """<html><head><script type="application/ld+json">{"@type": "ProductGroup", "name": "Acme X200",
"brand": "Acme", "hasVariant": [{"@type": "Product", "sku": "X200-B", "gtin13": "0001112223334",
"offers": {"@type": "Offer", "price": "199.00", "priceCurrency": "USD", "availability": "https://schema.org/OutOfStock",
"itemCondition": "https://schema.org/UsedCondition", "seller": {"@type": "Organization", "name": "ShopCo"}}}]}</script>
</head><body><div itemscope itemtype="https://schema.org/Product"><nav itemscope itemtype="https://schema.org/BreadcrumbList">
<span itemprop="name">Home</span></nav><h1 itemprop="name">Acme X200 headphones</h1>
<div itemprop="aggregateRating" itemscope itemtype="https://schema.org/AggregateRating">
<span itemprop="ratingValue">4.2</span><span itemprop="reviewCount">88</span></div></div></body></html>"""


def test_structured_variants_microdata_and_scopes():
    p = structured(LD_PAGE, "u")
    assert (p.name, p.brand, p.sku, p.gtin, p.price) == ("Acme X200", "Acme", "X200-B", "0001112223334", 199.0)
    assert (p.stock, p.condition, p.seller) == ("out_of_stock", "used", "ShopCo")
    assert (p.rating, p.rating_count) == (4.2, 88)  # from microdata, which JSON-LD lacked
    assert p.sources["price"] == "json-ld" and p.sources["rating"] == "microdata"


# ---- recipes ----


def page(i: int, price: float, name: str, stock: str = "In Stock") -> str:
    data = {"props": {"product": {"title": name, "price": {"current": price}, "ads": [{"price": 5.0}]}}}
    return (f'<html><body><script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>'
            f'<div class="nav"><span class="price">$5.00</span></div>'
            f'<main><h1 class="title t-{i}9x">{name}</h1><div id="buybox"><span data-testid="price">${price:,.2f}</span>'
            f'<p class="avail">{stock}</p></div></main></body></html>')


NAMES = ["Acme X200 Headphones", "Bolt Mouse M3", "Cora Kettle 1.7L", "Dyna Lamp D4"]
SAMPLES = [recipes.Sample(f"https://shop.test/p/{i}", page(i, 10.0 + i * 11.5, n),
                          Product(url="", name=n, price=10.0 + i * 11.5, currency="USD", stock="in_stock"))
           for i, n in enumerate(NAMES)]


def test_build_finds_stable_locators():
    recipe, report = recipes.build("shop.test", SAMPLES[:3], SAMPLES[3:])
    assert recipe.url_pattern == "^/p/"
    assert recipe.fields["price"] == {"json": '//script[@id="__NEXT_DATA__"]', "path": "props.product.price.current"}
    assert recipe.fields["name"]["path"] == "props.product.title"
    assert recipe.fields["stock"]["read"] == "stock" and recipe.fields["currency"] == {"const": "USD"}
    assert report["fields"]["price"]["held_out"] == "ok"
    got = recipe.apply(page(9, 77.0, "Echo Fan F1", "Currently unavailable"), "https://shop.test/p/9")
    assert (got.name, got.price, got.stock, got.currency) == ("Echo Fan F1", 77.0, "out_of_stock", "USD")
    assert got.sources["price"] == "recipe"


def test_build_outvotes_a_wrong_target():
    wrong = [recipes.Sample(s.url, s.html, Product(url="", name=s.want.name, price=s.want.price, currency="USD"))
             for s in SAMPLES]
    wrong[1].want.price = 44.0  # the extractor misread one page
    recipe, _ = recipes.build("shop.test", wrong[:3] + wrong[3:], [])
    assert recipe.fields["price"]["path"] == "props.product.price.current"


def test_propose_approve_reject(tmp_path, monkeypatch):
    monkeypatch.setattr(recipes, "PACKAGE_DIR", tmp_path / "pkg")
    monkeypatch.setattr(recipes, "FIXTURES", tmp_path / "fixtures")
    work = tmp_path / "work"
    for s in SAMPLES:
        recipes.save_sample(s.url, s.html, s.want, "product", work)
    assert recipes.propose_ready(work, recipes.Recipes(tmp_path / "pkg", work)) == ["shop.test"]
    assert "| price |" in (work / "proposed" / "shop.test.md").read_text()
    # Proposals never run: nothing is approved yet.
    assert recipes.Recipes(tmp_path / "pkg", work).for_url("https://shop.test/p/1") is None
    recipes.approve("shop.test", work)
    approved = recipes.Recipes(tmp_path / "pkg", work)
    assert approved.for_url("https://shop.test/p/1") is not None
    assert approved.for_url("https://shop.test/blog/1") is None  # outside its URL pattern
    assert len(list((tmp_path / "fixtures" / "shop.test").glob("*.html.gz"))) == 4
    fixture = json.loads(next((tmp_path / "fixtures" / "shop.test").glob("*.json")).read_text())
    assert set(fixture["expect"]) == set(approved.by_host["shop.test"].fields)  # what the reviewer approved
    assert not (work / "proposed" / "shop.test.yaml").exists()
    # An approved recipe used by the offline steps.
    p, used = read_offline("https://shop.test/p/7", page(7, 12.0, "Fizz Fan"), approved)
    assert used is not None and (p.name, p.price) == ("Fizz Fan", 12.0)
    # Rejecting leaves a marker so the site isn't proposed again.
    recipes.save_sample("https://other.test/p/1", SAMPLES[0].html, SAMPLES[0].want, "product", work)
    recipes.reject("other.test", work)
    assert (work / "rejected" / "other.test").exists()



def test_read_stock_and_condition_codes():
    for raw, want in [("IN_STOCK", "in_stock"), ("OUT_OF_STOCK", "out_of_stock"), ("InStock", "in_stock"),
                      ("https://schema.org/PreOrder", "preorder"), ("Only 3 left in stock", "in_stock"),
                      ("Currently unavailable", "out_of_stock")]:
        assert recipes.read("stock", raw) == want, raw
    assert recipes.read("condition", "Restored") == "refurbished"
    assert recipes.read("condition", "New") == "new"


SPECS = [{"Color": "Black", "Weight": "0.74 lb", "Buttons": "7"}, {"Color": "White", "Weight": "1.6 lb", "Buttons": "3"},
         {"Color": "Blue", "Weight": "2 lb", "Buttons": "5"}, {"Color": "Red", "Weight": "3 lb", "Buttons": "2"},
         {"Color": "Gray", "Weight": "4 lb", "Buttons": "9"}]


def spec_page(i: int, price: float, name: str, available: bool, table: bool = False) -> str:
    specs = [{"name": k, "value": v} for k, v in SPECS[i].items()]
    data = {"props": {"product": {"title": name, "price": price, "availability": "IN_STOCK" if available else
                                  "OUT_OF_STOCK", "condition": "New"}, "specs": [] if table else specs}}
    rows = "".join(f"<tr><th>{k}</th><td>{v}</td></tr>" for k, v in SPECS[i].items())
    return (f'<html><body><script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>'
            f'<h1 id="title">{name}</h1><span data-testid="price">${price:.2f}</span>'
            + (f'<table id="specs"><tbody>{rows}</tbody></table>' if table else "") + "</body></html>")


def spec_samples(table: bool = False) -> list[recipes.Sample]:
    out = []
    for i, n in enumerate(NAMES + ["Echo Fan F1"]):
        # A model lists a few specs, worded its own way, on some pages only.
        known = {"Colour": SPECS[i]["Color"], "Weight": SPECS[i]["Weight"], "Grip": "Ergonomic"} if i % 2 == 0 else {}
        want = Product(url="", name=n, price=10.0 + i, currency="USD", stock="in_stock" if i != 1 else "out_of_stock",
                       condition="new", specs=known)
        out.append(recipes.Sample(f"https://shop.test/p/{i}", spec_page(i, 10.0 + i, n, i != 1, table), want))
    return out


def test_build_learns_codes_and_specs_from_embedded_data():
    got = spec_samples()
    recipe, report = recipes.build("shop.test", got[:4], got[4:])
    assert recipe.fields["stock"]["path"] == "props.product.availability"
    assert recipe.fields["condition"]["path"] == "props.product.condition"
    assert recipe.fields["specs"] == {"json": '//script[@id="__NEXT_DATA__"]', "path": "props.specs",
                                      "pairs": ["name", "value"]}
    read = recipe.apply(got[1].html, got[1].url)  # a page whose specs weren't known
    assert read.specs == SPECS[1] and read.stock == "out_of_stock" and read.sources["specs"] == "recipe"


def test_build_learns_specs_from_a_table():
    got = spec_samples(table=True)
    recipe, _ = recipes.build("shop.test", got[:4], got[4:])
    assert recipe.fields["specs"] == {"rows": '//*[@id="specs"]//tbody/*', "pairs": "cells"}
    assert recipe.apply(got[3].html, got[3].url).specs == SPECS[3]


def test_misplaced_values_teach_nothing():
    assert not recipes._known("shipping", Product(url="", shipping="Out of stock"))
    assert recipes._known("shipping", Product(url="", shipping="Free shipping (3-5 business days)"))
    assert not recipes._known("specs", Product(url="", specs={"Color": "Black"}))  # one spec proves no list
    assert not recipes._known("stock", Product(url="", stock="unknown"))

# ---- matching ----


def test_model_tokens_and_matching():
    assert model_tokens("Sony WH-1000XM5 Wireless") == {"wh1000xm5"}
    ident = Identity("Sony WH-1000XM5", brand="Sony", models={"wh1000xm5"})
    assert ident.match(Product(url="", name="Sony WH1000XM5/B Headphones", brand="Sony"))[0] == "likely"
    assert ident.match(Product(url="", name="Sony WH-1000XM4 Headphones", brand="Sony"))[0] == "different"
    assert ident.match(Product(url="", name="Bose QC Ultra", brand="Bose"))[0] == "different"
    assert ident.match(Product(url="", name="Sony noise cancelling headphones"))[0] == "unsure"
    by_gtin = Identity("x", gtin="0027242923782")
    assert by_gtin.match(Product(url="", name="whatever", gtin="027242923782"))[0] == "exact"


def test_best_link_follows_the_model_not_the_cart():
    html = ('<a href="/cart">Sony WH-1000XM5 cart</a><a href="/login?next=/p/1">Sign in</a>'
            '<a href="https://elsewhere.test/p/wh-1000xm5">Sony WH-1000XM5</a>'
            '<a href="/p/wh-1000xm4-black">Sony WH-1000XM4</a><a href="/p/wh-1000xm5-black">Sony WH-1000XM5 Black</a>')
    ident = Identity("Sony WH-1000XM5", models={"wh1000xm5"})
    assert _best_link(html, "https://shop.test/search?q=x", ident, set()) == "https://shop.test/p/wh-1000xm5-black"
    assert _best_link(html, "https://shop.test/s", ident, {"https://shop.test/p/wh-1000xm5-black"}) is None


def test_search_name_and_editions():
    from chromint_llamaindex.compare import _search_name

    ref = Product(url="", name="Bose QuietComfort Headphones, Wireless Bluetooth Headphones, Black", brand="Bose")
    assert _search_name("B0CCZ26B5V", ref) == "Bose QuietComfort Headphones"
    ident = Identity("Bose QuietComfort Headphones", brand="Bose")
    assert ident.match(Product(url="", name="Bose QuietComfort Headphones", brand="Bose"))[0] == "likely"
    assert ident.match(Product(url="", name="Bose QuietComfort Ultra Headphones", brand="Bose")) == (
        "unsure", "name adds ultra")
    assert ident.match(Product(url="", name="Bose QuietComfort SC Headphones (2nd Gen)", brand="Bose")) == (
        "unsure", "name adds gen 2")
    pods = Identity("Apple AirPods Pro 2")
    assert pods.match(Product(url="", name="Apple AirPods Pro (2nd generation) - White"))[0] == "likely"
    mx = Identity("Logitech MX Master 3S", models={"3s"})
    assert mx.match(Product(url="", name="MX Master 3S Performance Mouse, Ultra-fast Scrolling"))[0] == "likely"
    assert mx.match(Product(url="", name="Refurbished MX Master 3S"))[0] == "likely"  # condition, not edition
    assert mx.match(Product(url="", name="MX Master 3S for Mac"))[0] == "unsure"


def test_cheapest_only_within_one_currency():
    from chromint_llamaindex.compare import Result, StoreRow

    def row(store, price, cur, cond="new", stock_="in_stock"):
        r = StoreRow(store, store, 1, f"https://{store}/p", match="likely")
        r.product = Product(url=r.url, name="X", price=price, currency=cur, condition=cond, stock=stock_)
        return r

    res = Result("X", Identity("X"), rows=[
        row("a.pk", 5000.0, "PKR"), row("b.com", 199.0, "USD"), row("c.com", 150.0, "USD", cond="used"),
        row("d.com", 120.0, "USD", stock_="out_of_stock"), row("e.com", 189.0, "USD")])
    assert res.currency() == "USD" and res.cheapest().store == "e.com"
    assert "Prices in PKR aren't compared" in res.to_markdown()


def test_country_of_url():
    from chromint_llamaindex.compare import country_of_url

    assert country_of_url("https://priceoye.pk/wireless-earbuds/bose/qc") == "pk"
    assert country_of_url("https://www.mega.com.pk/x") == "pk"
    assert country_of_url("https://www.argos.co.uk/product/1") == "gb"
    assert country_of_url("https://www.sony.com/za/electronics/wh-1000xm5") == "za"
    assert country_of_url("https://www.logitech.com/en-us/shop/p/mx-master-3s") == "us"
    assert country_of_url("https://www.logitech.com/en-gb/shop/p/mx-master-3s") == "gb"
    assert country_of_url("https://www.bestbuy.com/site/x") is None
    assert country_of_url("https://www.walmart.com/ip/x/1") is None  # "ip" isn't a country
    assert country_of_url("https://store.example.io/p/1") is None


def test_sellers_and_best_offer():
    from chromint_llamaindex.compare import Result, StoreRow

    agg = ('<script type="application/ld+json">{"@type": "Product", "name": "Acme X", "offers": {"@type": "AggregateOffer",'
           ' "lowPrice": "79.00", "highPrice": "120.00", "offerCount": 6, "priceCurrency": "USD"}}</script>')
    p = structured(agg)
    assert (p.price, p.best_offer_price, p.offer_count) == (79.0, 79.0, 6)
    _, g = llm_extract.ground({"page_type": "product", "seller": "Acme Outlet",
                               "other_offers": "New & Used (12) from $61.50"},
                              "Sold by Acme Outlet. New & Used (12) from $61.50", "u")
    assert (g.seller, g.best_offer_price, g.offer_count, g.best_offer_note) == ("Acme Outlet", 61.5, 12, "incl. used")

    def row(store, price, best=None):
        r = StoreRow(store, store, 1, f"https://{store}/p", match="likely")
        r.product = Product(url=r.url, name="X", price=price, currency="USD", condition="new", stock="in_stock",
                            best_offer_price=best, offer_count=12 if best else None, best_offer_note="incl. used")
        return r

    res = Result("X", Identity("X"), rows=[row("a.com", 199.0, best=150.0), row("b.com", 189.0)])
    assert res.cheapest().store == "b.com" and res.cheaper_elsewhere(res.cheapest()).store == "a.com"
    md = res.to_markdown()
    assert "from $150.00 (12 offers, incl. used)" in md and "From any seller: **a.com**" in md


def test_review_link_and_star_grounding():
    from chromint_llamaindex.compare import _review_link

    html = ('<a href="#reviews">4.6 (1,204 reviews)</a><a href="/reviews/write/123">Write a review</a>'
            '<a href="/login?next=/reviews/123">Sign in to see reviews</a><a href="https://other.test/reviews/1">x</a>'
            '<a href="/site/reviews/acme-x200/123">See all customer reviews</a>')
    assert _review_link(html, "https://shop.test/p/acme-x200/123", set()) == "https://shop.test/site/reviews/acme-x200/123"
    assert _review_link('<a href="#reviews">Reviews</a>', "https://shop.test/p/1", set()) is None
    store_reviews = '<a href="/review/customer/">Customer reviews</a>'  # the store's, not the product's
    assert _review_link(store_reviews, "https://shop.test/dyson-v15-detect", set()) is None
    dyson = '<a href="/vacuum-cleaners/cordless/v15/reviews">Reviews</a>'
    assert _review_link(dyson, "https://d.test/vacuum-cleaners/cordless/v15/detect-yellow", set()) == \
        "https://d.test/vacuum-cleaners/cordless/v15/reviews"
    text = "5 stars 812 4 stars 201 3 stars 64 2 stars 31 1 star 96 Great sound, long battery."
    _, p = llm_extract.ground({"page_type": "product", "stars": {"5": "812", "4": "201", "3": "64", "2": "31", "1": "96"},
                               "review_snippets": ["Great sound, long battery."]}, text, "u")
    assert p.stars == {5: 67, 4: 17, 3: 5, 2: 3, 1: 8} and p.review_snippets == ["Great sound, long battery."]
    _, bad = llm_extract.ground({"page_type": "product", "stars": {"5": "70%", "4": "20%", "3": "10%"}}, text, "u")
    assert bad.stars == {}  # not printed on the page


async def test_stale_recipe_repair_cycle(tmp_path, monkeypatch):
    """An approved recipe stops finding the price after a site change: the
    page falls back to the model, the recipe is marked stale, old samples
    are archived, new pages become samples, and a repair is proposed."""
    from datetime import date, timedelta

    from chromint_llamaindex import productpage

    monkeypatch.setattr(recipes, "PACKAGE_DIR", tmp_path / "pkg")
    monkeypatch.setattr(recipes, "FIXTURES", tmp_path / "fixtures")
    work = tmp_path / "work"
    for s in SAMPLES:
        recipes.save_sample(s.url, s.html, s.want, "product", work)
    recipes.propose("shop.test", work)
    recipes.approve("shop.test", work)
    approved = recipes.Recipes(tmp_path / "pkg", work)

    def changed(i, price, name):  # the site moved its data
        data = {"props": {"item": {"label": name, "cost": price}}}
        return (f'<html><body><script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>'
                f'<main><h2 class="pname">{name}</h2><b class="cost">${price:,.2f}</b><i>In Stock</i></main></body></html>')

    async def fake_extract(html, url, client, title=None):  # the model reads the changed page
        import re as re_

        name = re_.search(r'class="pname">([^<]+)', html).group(1)
        price = float(re_.search(r'class="cost">\$([\d.,]+)', html).group(1).replace(",", ""))
        p = Product(url=url, name=name, price=price, currency="USD", stock="in_stock")
        p.sources = {"name": "llm", "price": "llm", "currency": "llm", "stock": "llm"}
        return "product", p

    monkeypatch.setattr(productpage.llm_extract, "extract", fake_extract)
    kind, p, notes = await productpage.read_product("https://shop.test/p/20", changed(20, 31.0, "Gale Fan G2"),
                                                    recipes=approved, llm=object())
    assert (kind, p.price, p.sources["price"]) == ("product", 31.0, "llm")
    assert notes["stale_recipe"] == ["name", "price"] and (work / "stale" / "shop.test.json").exists()
    assert not list((work / "samples" / "shop.test").glob("*.json"))  # archived
    assert list((work / "samples" / "shop.test").glob("before-*/*.json"))
    for i, (n, price) in enumerate([("Hale Lamp H1", 12.5), ("Iris Kettle I3", 44.0), ("Jolt Mouse J7", 19.99)]):
        recipes.save_sample(f"https://shop.test/p/{30 + i}", changed(30 + i, price, n),
                            Product(url="", name=n, price=price, currency="USD"), "product", work)
    assert recipes.propose_ready(work, approved) == ["shop.test"]
    repair = recipes.Recipe.from_yaml((work / "proposed" / "shop.test.yaml").read_text())
    assert repair.fields["price"]["path"] == "props.item.cost"
    recipes.approve("shop.test", work)
    assert len(list((tmp_path / "fixtures" / "shop.test").glob("*.json"))) == 3  # old pages replaced
    assert not (work / "stale" / "shop.test.json").exists()
    # A rejection expires after REJECT_DAYS.
    recipes.save_sample("https://two.test/p/1", SAMPLES[0].html, SAMPLES[0].want, "product", work)
    for i in (1, 2):
        recipes.save_sample(f"https://two.test/p/{i + 1}", SAMPLES[i].html, SAMPLES[i].want, "product", work)
    recipes.reject("two.test", work)
    assert "two.test" not in recipes.propose_ready(work, recipes.Recipes(tmp_path / "pkg", work))
    old = (date.today() - timedelta(days=recipes.REJECT_DAYS + 1)).isoformat()
    (work / "rejected" / "two.test").write_text(old)
    assert "two.test" in recipes.propose_ready(work, recipes.Recipes(tmp_path / "pkg", work))


async def test_same_product_decider():
    import httpx

    from chromint_llamaindex import same
    from chromint_llamaindex.config import Settings

    def reply(p, relation):
        return httpx.MockTransport(lambda req: httpx.Response(200, json={"answers": {
            "same_product": {"noul": p}, "relation": {"choice": relation}}}))

    s = Settings(codiv_api_key="k")
    prod = Product(url="u", name="Bose QC Ultra Headphones")
    async with httpx.AsyncClient(transport=reply(0.9, "same")) as http:
        assert (await same.decide("bose quietcomfort ultra headphones", prod, s, http)).verdict == "likely"
        # An edition word the rules saw can't be overruled into a match.
        assert (await same.decide("dyson v15 detect", prod, s, http, may_promote=False)).verdict == "unsure"
    async with httpx.AsyncClient(transport=reply(0.1, "different_model")) as http:
        assert (await same.decide("q", prod, s, http, may_promote=False)).verdict == "different"
    async with httpx.AsyncClient(transport=reply(0.5, "same")) as http:
        assert (await same.decide("q", prod, s, http)).verdict == "unsure"


async def test_price_filled_by_javascript_is_rendered(tmp_path, monkeypatch):
    from chromint_llamaindex.compare import Budget, Comparison, StoreRow
    from chromint_llamaindex.judge import Verdict
    from chromint_llamaindex.ladder import Attempt, Fetched

    def page(offers):
        ld = {"@context": "https://schema.org", "@type": "Product", "name": "Acme X200 Blender", "brand": "Acme"}
        if offers:
            ld["offers"] = {"@type": "Offer", "price": "64.99", "priceCurrency": "USD",
                            "availability": "https://schema.org/InStock"}
        return f'<html><body><h1>Acme X200 Blender</h1><script type="application/ld+json">{json.dumps(ld)}</script></body></html>'

    ok = Verdict(True, "content", None, "heuristic")

    async def fake_extract(html, url, client, title=None):  # the model reads what the page shows
        p = Product(url=url, name="Acme X200 Blender")
        p.sources = {"name": "llm"}
        if "64.99" in html:
            p.price, p.currency, p.stock = 64.99, "USD", "in_stock"
            p.sources.update(price="llm", currency="llm", stock="llm")
        return "product", p

    from chromint_llamaindex import productpage

    monkeypatch.setattr(productpage.llm_extract, "extract", fake_extract)

    class Ladder:
        browser_budget = None
        rendered: list[str] = []

        async def fetch(self, url):
            return Fetched(url, url, 200, page(False), "", "text/html", "http", ok, [Attempt("http", 0.1, 200, ok)])

        async def render(self, url, until=None, wait=10.0):
            self.rendered.append(url)
            self.browser_budget -= 1
            return Fetched(url, url, 200, page(True), "", "text/html", "browser", ok, [Attempt("browser", 2.0, 200, ok)])

        async def aclose(self):
            pass

    lad = Ladder()
    c = Comparison(ladder=lad, budget=Budget(max_browser=1), save_samples=False, use_decider=False)
    c.recipes = recipes.Recipes(tmp_path, tmp_path)
    c._start()

    async def allowed(url):
        return True

    c._allowed = allowed
    row = StoreRow("shop.test", "Shop", 1, "https://shop.test/p/x200")
    await c._visit(row, Identity("acme x200 blender"), object())
    assert lad.rendered == ["https://shop.test/p/x200"]
    assert row.product.price == 64.99 and "rendered" in row.product.sources["price"]
    assert row.via.startswith("browser") and c.used["browser"] == 1
    # No browser visits left: the page stays priceless and isn't rendered.
    c._start()
    c.ladder.browser_budget = 0
    row2 = StoreRow("shop.test", "Shop", 1, "https://shop.test/p/x200")
    await c._visit(row2, Identity("acme x200 blender"), object())
    assert len(lad.rendered) == 1 and row2.product is None


def test_stock_wording_is_verbatim_and_elements_are_spaced():
    page = "<html><body><main><h1>Acme X200</h1><span>$56.72</span><span>1 each</span>" \
           "<a>Read more</a><b>Out of stock</b></main></body></html>"
    text = llm_extract.visible_text(page)
    assert "$56.72 1 each" in text and "Read more Out of stock" in text
    _, p = llm_extract.ground({"page_type": "product", "stock_text": "In stock"}, text, "u")
    assert p.stock is None  # "in" and "stock" are on the page, "In stock" isn't
    _, p = llm_extract.ground({"page_type": "product", "stock_text": "Out of stock"}, text, "u")
    assert p.stock == "out_of_stock"


def test_a_zero_price_is_not_a_sample(tmp_path):
    """Shopify shows 0.00 for a product that isn't for sale; learning a
    price locator from it would teach the recipe to read 0."""
    s = SAMPLES[0]
    free = dataclasses.replace(s.want, price=0.0)
    assert recipes.save_sample(s.url, s.html, free, "product", tmp_path) is False
    assert recipes.save_sample(s.url, s.html, s.want, "product", tmp_path) is True
    assert len(list((tmp_path / "samples").rglob("*.json"))) == 1


async def test_a_price_only_recipe_is_not_stale_for_the_name(tmp_path, monkeypatch):
    """Verizon's and Razer's recipes read the price but not the name, which
    the model reads. Finding no name is what they do, not a site change."""
    from chromint_llamaindex import productpage

    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "shop.test.yaml").write_text(
        "host: shop.test\nurl_pattern: ^/p/\nfields:\n  price: {xpath: '//b[@class=\"cost\"]', read: money}\n")
    approved = recipes.Recipes(tmp_path / "pkg", tmp_path / "work")
    html = '<html><body><h2>Gale Fan G2</h2><b class="cost">$31.00</b></body></html>'

    async def fake_extract(html, url, client, title=None):
        p = Product(url=url, name="Gale Fan G2", price=31.0, currency="USD", stock="in_stock")
        p.sources = {"name": "llm", "price": "llm", "currency": "llm", "stock": "llm"}
        return "product", p

    monkeypatch.setattr(productpage.llm_extract, "extract", fake_extract)
    _, p, notes = await productpage.read_product("https://shop.test/p/1", html, recipes=approved, llm=object())
    assert (p.name, p.price, p.sources["price"]) == ("Gale Fan G2", 31.0, "recipe")
    assert "stale_recipe" not in notes and not (tmp_path / "work" / "stale").exists()
