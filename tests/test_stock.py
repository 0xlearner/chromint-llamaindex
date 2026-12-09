from chromint_llamaindex import stock


def test_schema_values():
    assert stock.from_schema("https://schema.org/InStock") == "in_stock"
    assert stock.from_schema("http://schema.org/SoldOut") == "out_of_stock"
    assert stock.from_schema("PreOrder") == "preorder"
    assert stock.from_schema("BackOrder") == "backorder"
    assert stock.from_schema("SomethingNew") == "unknown"
    assert stock.from_schema(None) is None and stock.from_schema("") is None


def test_page_wording():
    assert stock.from_text("In Stock") == ("in_stock", None)
    assert stock.from_text("Only 3 left in stock - order soon.") == ("in_stock", 3)
    assert stock.from_text("Currently unavailable.") == ("out_of_stock", None)
    assert stock.from_text("Temporarily out of stock. We are working hard to be back in stock.")[0] == "backorder"
    assert stock.from_text("Available to ship in 1-2 days.")[0] == "backorder"
    assert stock.from_text("This item will be released on March 3, 2027.")[0] == "preorder"
    assert stock.from_text("Stock Info: Available")[0] == "in_stock"
    assert stock.from_text("Email me when available")[0] == "out_of_stock"
    assert stock.from_text("Google Assistant is only available for Android")[0] == "unknown"
    assert stock.from_text(None) == (None, None)
