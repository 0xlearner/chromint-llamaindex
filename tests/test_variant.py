from chromint_llamaindex.compare import Identity, Result, StoreRow, _best_link
from chromint_llamaindex.product import Product
from chromint_llamaindex.variant import Want, capacity_of, from_name, size_of


def test_want_from_query():
    w = Want.from_query("Instant Pot Duo 7-in-1 6 quart black")
    assert (w.base, w.color, w.capacity, w.size) == ("instant pot duo 7-in-1", "black", "6 qt", None)
    w = Want.from_query("Apple iPhone 15 128GB Blue")
    assert (w.base, w.color, w.capacity) == ("apple iphone 15", "blue", "128 gb")
    assert Want.from_query("Nike Pegasus 41 size 10").size == "size 10"
    assert Want.from_query("Samsung 55 inch QLED").size == "55 in"
    plain = Want.from_query("Logitech MX Master 3S")
    assert plain.base == "Logitech MX Master 3S" and not plain.any()
    explicit = Want.from_query("Sony WH-1000XM5", color="Silver", capacity="256GB")
    assert (explicit.color, explicit.capacity) == ("silver", "256 gb")


def test_units_and_names():
    assert capacity_of("6-Quart") == capacity_of("6 qt") == "6 qt"
    assert capacity_of("1.5 Liters") == "1.5 l" and capacity_of("256GB") == "256 gb"
    assert size_of("Size: XL") == "size xl" and size_of('65" TV') == "65 in"
    assert from_name("Dyson V15 Detect | Yellow/Nickel") == {"color": "yellow/nickel"}
    assert from_name("iPad Air 11-inch 256GB Space Grey") == {"color": "space gray", "capacity": "256 gb", "size": "11 in"}


def test_check():
    w = Want.from_query("Instant Pot Duo 6 quart")
    assert w.check(Product(url="", capacity="6-Quart"))[0] == "yes"
    assert w.check(Product(url="", capacity="3 Qt")) == ("no", "capacity 3 Qt, wanted 6 qt")
    assert w.check(Product(url="", name="Instant Pot Duo"))[0] == "unknown"
    nickel = Want.from_query("Dyson V15 nickel")
    assert nickel.check(Product(url="", color="Yellow/Nickel"))[0] == "yes"
    assert Want.from_query("x").check(Product(url="", color="Red")) == ("yes", "")


def test_cheapest_is_the_wanted_variant():
    want = Want.from_query("Sony WH-1000XM5 silver")

    def row(store, price, color):
        r = StoreRow(store, store, 1, f"https://{store}/p", match="likely")
        r.product = Product(url=r.url, name="Sony WH-1000XM5", price=price, currency="USD", condition="new",
                            stock="in_stock", color=color)  # fmt: skip
        r.variant, r.variant_why = want.check(r.product)
        return r

    res = Result("Sony WH-1000XM5 silver", Identity(want.base), want=want,
                 rows=[row("a.com", 248.0, "Black"), row("b.com", 279.0, "Silver"), row("c.com", 265.0, None)])  # fmt: skip
    assert res.cheapest().store == "b.com"  # confirmed silver beats a cheaper "maybe"
    md = res.to_markdown()
    assert "Variant wanted: silver" in md and "| Black ✗ |" in md and "a.com: color Black, wanted silver" in md
    res.rows = [r for r in res.rows if r.store != "b.com"]
    assert res.cheapest().store == "c.com"  # none confirmed: the unconfirmed one, flagged
    assert "(the page doesn't show its variant)" in res.to_markdown()


def test_link_to_the_wanted_variant():
    html = ('<a href="/p/wh-1000xm5-black">Sony WH-1000XM5 Black</a>'
            '<a href="/p/wh-1000xm5-silver">Sony WH-1000XM5 Silver</a><a href="/silver-deals">Silver deals</a>')  # fmt: skip
    ident = Identity("sony wh-1000xm5", models={"wh1000xm5"})
    want = Want.from_query("Sony WH-1000XM5 silver")
    got = _best_link(html, "https://shop.test/p/wh-1000xm5-black", ident, {"https://shop.test/p/wh-1000xm5-black"}, want)
    assert got == "https://shop.test/p/wh-1000xm5-silver"


def test_capacities_are_not_model_numbers():
    from chromint_llamaindex.compare import model_tokens

    assert model_tokens("Instant Pot Duo 7-in-1 6QT 128GB 55-inch") == set()
    assert model_tokens("Sony WH-1000XM5") == {"wh1000xm5"}
    ident = Identity("instant pot duo")
    assert ident.match(Product(url="", name="Instant Pot Duo 6QT Multi-Use Pressure Cooker"))[0] == "likely"
