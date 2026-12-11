"""Read a product page into a `Product`. Which source wins, per field:

    Amazon's own parser > a reviewed recipe > a model reading the page text
    (grounded) > JSON-LD / microdata / OpenGraph

Declared data comes last because eval/products.py found it stale or wrong
more often than the grounded model: template stock ("InStock" on sold-out
pages), the regular price beside a sale, the store as the brand. It still
fills whatever the others leave empty, and it's all there is without a
model. The model is asked unless Amazon's parser or a recipe already gave
the name, price, stock and rating.
"""

from __future__ import annotations

from typing import Any

import httpx

from . import llm_extract, variant
from .extract import structured
from .product import Product
from .recipes import REQUIRED, Recipe, Recipes
from .sites import amazon

#: Without these the model is asked (if allowed).
CORE = ("name", "price", "stock", "rating")


def _own(url: str, html: str, recipes: Recipes | None) -> tuple[Product | None, Recipe | None]:
    """A site's own reader: Amazon's parser or an approved recipe."""
    if amazon.is_product_url(url):
        parsed = amazon.parse_product(html, url)
        if parsed is not None:
            return amazon.to_product(parsed, url), None
    recipe = recipes.for_url(url) if recipes else None
    return (recipe.apply(html, url), recipe) if recipe else (None, None)


def read_offline(url: str, html: str, recipes: Recipes | None = None) -> tuple[Product | None, Recipe | None]:
    """The steps that need no model: (product or None, recipe used)."""
    own, recipe = _own(url, html, recipes)
    declared = structured(html, url)
    if own is None:
        return declared, None
    return own.fill(declared), recipe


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
    own, recipe = _own(url, html, recipes)  # Amazon's parser or a recipe
    declared = structured(html, url)
    notes: dict[str, Any] = {"recipe": recipe.host if recipe else None, "asked_model": False}
    product = own
    page_type = "product" if own and own.name and own.price is not None else None
    if llm is not None and (own is None or own.missing(*CORE)):
        notes["asked_model"] = True
        got = await llm_extract.extract(html, url, llm, title=title)
        if got is not None:
            kind, read = got
            if page_type is None:
                page_type = kind
            if kind == "product" or own is not None:
                product = product.fill(read) if product else read
    if page_type is None and declared and declared.name and declared.price is not None:
        page_type = "product"  # no model: the page's own declaration decides
    if page_type == "product":
        product = product.fill(declared) if product else declared
    if recipe and product and product.price is not None:
        # Stale means the recipe lost a field it reads: a price-only recipe
        # (the model reads the name) isn't stale for not finding the name.
        missed = [f for f in REQUIRED if f in recipe.fields and product.sources.get(f) != "recipe"]
        if missed and recipes:  # the page has them, the recipe no longer finds them
            recipes.mark_stale(recipe, url, missed)
            notes["stale_recipe"] = missed
    if product is not None and not (product.name or product.price is not None):
        product = None
    if product is not None:  # the variant a name carries ("..., 6 Quart, Black")
        for kind, value in variant.from_name(product.name).items():
            if getattr(product, kind) is None:
                setattr(product, kind, value)
                product.sources[kind] = "name"
    return page_type or ("product" if product else "unknown"), product, notes
