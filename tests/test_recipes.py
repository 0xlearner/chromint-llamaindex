"""Every approved recipe, checked on the pages it was reviewed with."""

import gzip
import json
from pathlib import Path

import pytest

from chromint_llamaindex import recipes

CASES = [
    (r, fx)
    for r in recipes.Recipes().by_host.values()
    for fx in sorted((recipes.FIXTURES / r.host).glob("*.json"))
]


@pytest.mark.skipif(not CASES, reason="no approved recipes yet")
@pytest.mark.parametrize("recipe,fixture", CASES, ids=[f"{r.host}-{f.stem}" for r, f in CASES])
def test_recipe_reads_its_pages(recipe, fixture):
    case = json.loads(fixture.read_text())
    html = gzip.open(fixture.with_suffix(".html.gz"), "rt").read()
    got = recipe.apply(html, case["url"])
    for name, want in case["expect"].items():
        if want is not None and name in recipe.fields:
            assert recipes.same(name, want, getattr(got, name)), (name, want, getattr(got, name))
