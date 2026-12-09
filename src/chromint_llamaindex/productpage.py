"""Read a product page into a `Product`, cheapest step first:

    Amazon's own parser -> a reviewed recipe -> JSON-LD / microdata /
    OpenGraph -> a model reading the page text (grounded; optional)

Each step fills only what the steps before it left empty. The model is asked
only while the name, price or stock is still missing.
"""

from __future__ import annotations

from typing import Any

import httpx

from . import llm_extract
from .extract import structured
from .product import Product
from .recipes import REQUIRED, Recipe, Recipes
from .sites import amazon

#: Without these the model is asked (if allowed).
CORE = ("name", "price", "stock")


def read_offline(url: str, html: str, recipes: Recipes | None = None) -> tuple[Product | None, Recipe | None]:
    """The steps that need no model: (product or None, recipe used)."""
    if amazon.is_product_url(url):
        parsed = amazon.parse_product(html, url)
        if parsed is not None:
            return amazon.to_product(parsed, url), None
    recipe = recipes.for_url(url) if recipes else None
    found = recipe.apply(html, url) if recipe else None
    declared = structured(html, url)
    if found is None:
        return declared, None
    return found.fill(declared), recipe


async def read_product(
    url: str,
    html: str,
    *,
    recipes: Recipes | None = None,
    llm: httpx.AsyncClient | None = None,
    title: str | None = None,
) -> tuple[str, Product | None, dict[str, Any]]:
    """(page_type, product, notes). page_type: product | listing | article |
    other | unknown (no model and nothing declared)."""
    product, recipe = read_offline(url, html, recipes)
    notes: dict[str, Any] = {"recipe": recipe.host if recipe else None, "asked_model": False}
    page_type = "product" if product and product.name and product.price is not None else None
    if llm is not None and (product is None or product.missing(*CORE)):
        notes["asked_model"] = True
        got = await llm_extract.extract(html, url, llm, title=title)
        if got is not None:
            kind, read = got
            page_type = page_type or kind
            product = product.fill(read) if product else (read if kind == "product" else None)
    if recipe and product and product.price is not None:
        missed = [f for f in REQUIRED if product.sources.get(f) != "recipe"]
        if missed and recipes:  # the page has them, the recipe no longer finds them
            recipes.mark_stale(recipe, url, missed)
            notes["stale_recipe"] = missed
    if product is not None and not (product.name or product.price is not None):
        product = None
    return page_type or ("product" if product else "unknown"), product, notes
