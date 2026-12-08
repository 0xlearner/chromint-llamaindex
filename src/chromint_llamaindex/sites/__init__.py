"""Site parsers: a page's text and metadata when a generic render would lose
what matters. `parse` returns None for pages no parser claims."""

from __future__ import annotations

from typing import Any

from . import amazon


def parse(url: str, page: str) -> tuple[str, dict[str, Any]] | None:
    if amazon.is_product_url(url):
        product = amazon.parse_product(page, url)
        if product is not None:
            return amazon.to_markdown(product), {"parser": "amazon", **amazon.metadata(product)}
    return None
