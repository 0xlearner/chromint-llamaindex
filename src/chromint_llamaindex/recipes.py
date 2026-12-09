"""Per-site extraction recipes: learned from pages, used only after review.

A recipe is data, not code: for each field, where to find it on the page
(an XPath, or a path into the page's embedded JSON such as __NEXT_DATA__)
and how to read it (money, count, stock wording, ...).

    host: www.walmart.com
    url_pattern: ^/ip/
    fields:
      price: {json: '//script[@id="__NEXT_DATA__"]', path: props.pageProps...price}
      name:  {xpath: '//h1[@id="main-title"]'}
      stock: {xpath: '//*[@data-testid="fulfillment-badge"]', read: stock}

Life cycle (`python -m chromint_llamaindex.recipes ...`):

    sample URL     fetch URL and 2-3 sibling product pages on its site
    propose HOST   build a recipe from that site's samples (>= 3), checked
                   on a page it wasn't built from -> .recipes/proposed/
    review HOST    show what it extracts, then approve / reject
    list           samples, proposals, approved and stale recipes

Approving moves the recipe to sites/recipes/ and its pages to
tests/fixtures/recipes/, where tests/test_recipes.py checks them. Proposals
never run; an approved recipe that stops finding the price or name is
marked stale and the page falls back to the generic steps.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml
from lxml import html as lxml_html

from . import stock
from .product import Product

PACKAGE_DIR = Path(__file__).parent / "sites" / "recipes"
REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "tests" / "fixtures" / "recipes"
WORK = Path(".recipes")

#: How each field's raw text is read.
READ = {
    "price": "money", "list_price": "money", "rating": "number", "rating_count": "count",
    "stock": "stock", "condition": "condition",
}  # fmt: skip
#: Fields a recipe learns (currency is learned as a constant).
LEARN = ("name", "brand", "model", "gtin", "mpn", "sku", "price", "list_price",
         "stock", "condition", "seller", "rating", "rating_count")  # fmt: skip
#: Days a rejected site isn't proposed again.
REJECT_DAYS = 30
#: Without these an applied recipe is considered broken (stale).
REQUIRED = ("name", "price")


# ---- reading values -------------------------------------------------------


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    m = re.search(r"\d[\d,]*(?:\.\d+)?", str(value or ""))
    return float(m.group(0).replace(",", "")) if m else None


def _count(value: Any) -> int | None:
    text = str(value or "")
    if m := re.search(r"(\d+(?:\.\d)?)\s?[kK]\b", text):
        return int(float(m.group(1)) * 1000)
    n = _number(value)
    return int(n) if n is not None else None


def read(kind: str, value: Any) -> Any:
    if value is None:
        return None
    if kind == "money" or kind == "number":
        return _number(value)
    if kind == "count":
        return _count(value)
    if kind == "stock":
        status = stock.from_schema(value) if "schema.org" in str(value) else None
        return status or stock.from_text(str(value))[0]
    if kind == "condition":
        return stock.condition_from_schema(value) or stock.condition_from_text(str(value))
    text = " ".join(str(value).split())
    return text or None


def _norm(text: Any) -> str:
    return " ".join(re.sub(r"[^a-z0-9.]+", " ", str(text).lower()).split())


def same(field_name: str, expected: Any, got: Any) -> bool:
    if expected is None or got is None:
        return False
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        return isinstance(got, (int, float)) and abs(float(expected) - float(got)) < 0.005
    return _norm(expected) == _norm(got)


# ---- locating values ------------------------------------------------------


def _tree(page: str) -> Any:
    try:
        return lxml_html.document_fromstring(page) if page.strip() else None
    except Exception:
        return None


def _json_at(data: Any, path: str) -> Any:
    for part in re.findall(r"[^.\[\]]+|\[\d+\]", path):
        if part.startswith("["):
            i = int(part[1:-1])
            data = data[i] if isinstance(data, list) and i < len(data) else None
        else:
            data = data.get(part) if isinstance(data, dict) else None
        if data is None:
            return None
    return data


class Page:
    """A parsed page, with its embedded JSON scripts parsed once."""

    def __init__(self, html: str, url: str = "") -> None:
        self.html, self.url = html, url
        self.root = _tree(html)
        self._json: dict[str, Any] = {}

    def json(self, script_xpath: str) -> Any:
        if script_xpath not in self._json:
            nodes = self.root.xpath(script_xpath) if self.root is not None else []
            try:
                self._json[script_xpath] = json.loads(nodes[0].text or "") if nodes else None
            except ValueError:
                self._json[script_xpath] = None
        return self._json[script_xpath]

    def locate(self, loc: dict[str, Any]) -> tuple[Any, Any]:
        """(raw value, element or None) for one locator."""
        if "const" in loc:
            return loc["const"], None
        if "json" in loc:
            return _json_at(self.json(loc["json"]), loc["path"]), None
        if self.root is None:
            return None, None
        try:
            nodes = self.root.xpath(loc["xpath"])
        except Exception:
            return None, None
        for el in nodes:
            raw = el.get(loc["attr"]) if loc.get("attr") else el.text_content()
            if raw is not None and str(raw).strip():
                return raw, el
        return None, None

    def value(self, field_name: str, loc: dict[str, Any]) -> Any:
        raw, _ = self.locate(loc)
        return read(loc.get("read") or READ.get(field_name, "text"), raw)


# ---- recipes --------------------------------------------------------------


@dataclass
class Recipe:
    host: str
    url_pattern: str = ""
    fields: dict[str, dict[str, Any]] = field(default_factory=dict)
    info: dict[str, Any] = field(default_factory=dict)

    def matches(self, url: str) -> bool:
        parts = urlsplit(url)
        return parts.hostname == self.host and bool(re.search(self.url_pattern or "", parts.path))

    def apply(self, html: str, url: str) -> Product:
        page = Page(html, url)
        p = Product(url=url)
        for name, loc in self.fields.items():
            if name == "currency":
                p.currency = loc.get("const")
            elif name == "stock":
                raw, _ = page.locate(loc)
                if raw is not None:
                    p.stock, p.stock_left = stock.from_text(str(raw)) if "schema.org" not in str(raw) else (
                        stock.from_schema(raw), None)  # fmt: skip
            else:
                setattr(p, name, page.value(name, loc))
        p.sources = {k: "recipe" for k in self.fields if getattr(p, k, None) is not None}
        return p

    def to_yaml(self) -> str:
        data = {"host": self.host, "url_pattern": self.url_pattern, "fields": self.fields, **self.info}
        return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=200)

    @classmethod
    def from_yaml(cls, text: str) -> Recipe:
        data = yaml.safe_load(text)
        host, pattern, fields_ = data.pop("host"), data.pop("url_pattern", ""), data.pop("fields", {})
        return cls(host, pattern, fields_, data)


class Recipes:
    """The approved recipes shipped in sites/recipes/."""

    def __init__(self, directory: Path = PACKAGE_DIR, work: Path = WORK) -> None:
        self.work = work
        self.by_host: dict[str, Recipe] = {}
        for path in sorted(directory.glob("*.yaml")):
            r = Recipe.from_yaml(path.read_text())
            self.by_host[r.host] = r

    def for_url(self, url: str) -> Recipe | None:
        r = self.by_host.get(urlsplit(url).hostname or "")
        return r if r and r.matches(url) else None

    def mark_stale(self, recipe: Recipe, url: str, missing: list[str]) -> None:
        """Note that `recipe` missed fields on a page that has them. The
        first time, the site's samples are archived: a repair must learn
        from pages of the changed site, not from the old ones."""
        path = self.work / "stale" / f"{recipe.host}.json"
        first = not path.exists()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"url": url, "missing": missing, "on": date.today().isoformat()}))
        d = self.work / "samples" / recipe.host
        if first and d.exists():
            old = d / f"before-{date.today().isoformat()}"
            old.mkdir(exist_ok=True)
            for f in list(d.glob("*.json")) + list(d.glob("*.html.gz")):
                f.rename(old / f.name)


# ---- learning a recipe ----------------------------------------------------

#: Attributes stable enough to anchor an XPath on (classes come last).
_ANCHORS = ("id", "data-testid", "itemprop", "data-test", "data-automation-id", "data-qa", "data-cy", "name")
_HASHY = re.compile(r"\d{3,}|[a-z]+-[a-z0-9]{5,}$|^[a-zA-Z0-9_-]{6}$")


def _candidates_json(page: Page, field_name: str, want: Any) -> list[dict[str, Any]]:
    if page.root is None:
        return []
    out = []
    for script in page.root.xpath('//script[@id][not(@type="application/ld+json")]'):
        xp = f'//script[@id="{script.get("id")}"]'
        data = page.json(xp)
        if data is None:
            continue
        stack: list[tuple[str, Any]] = [("", data)]
        seen = 0
        while stack and seen < 200_000:
            path, node = stack.pop()
            seen += 1
            if isinstance(node, dict):
                stack += [(f"{path}.{k}" if path else str(k), v) for k, v in node.items() if re.fullmatch(r"[\w$-]+", str(k))]
            elif isinstance(node, list):
                stack += [(f"{path}[{i}]", v) for i, v in enumerate(node[:30])]
            elif node is not None and same(field_name, want, read(READ.get(field_name, "text"), node)):
                out.append({"json": xp, "path": path})
    return sorted(out, key=lambda c: len(c["path"]))[:40]


def _xpaths_for(el: Any) -> list[tuple[int, str]]:
    tag = el.tag if isinstance(el.tag, str) else "*"
    found: list[tuple[int, str]] = []
    for rank, attr in enumerate(_ANCHORS):
        v = el.get(attr)
        if v and '"' not in v and not _HASHY.search(v):
            found.append((rank, f'//{tag}[@{attr}="{v}"]'))
    for anc in el.iterancestors():
        v = anc.get("id")
        if v and '"' not in v and not _HASHY.search(v):
            cls = [c for c in (el.get("class") or "").split() if not _HASHY.search(c)]
            inner = f'{tag}[contains(concat(" ",normalize-space(@class)," ")," {cls[0]} ")]' if cls else tag
            found.append((10, f'//*[@id="{v}"]//{inner}'))
            break
    for c in (el.get("class") or "").split():
        if not _HASHY.search(c) and '"' not in c:
            found.append((20, f'//{tag}[contains(concat(" ",normalize-space(@class)," ")," {c} ")]'))
    return found


def _candidates_dom(page: Page, field_name: str, want: Any) -> list[dict[str, Any]]:
    if page.root is None:
        return []
    kind = READ.get(field_name, "text")
    out: list[tuple[int, dict[str, Any]]] = []
    for el in page.root.iter():
        if not isinstance(el.tag, str) or el.tag in ("script", "style", "noscript", "head", "html", "body"):
            continue
        for attr, raw in el.attrib.items():  # values kept in attributes (content="109.99")
            if attr in ("content", "value") or attr.startswith("data-"):
                if raw and len(raw) < 200 and same(field_name, want, read(kind, raw)):
                    for rank, xp in _xpaths_for(el):
                        out.append((rank + 1, {"xpath": xp, "attr": attr}))
        text = " ".join(el.text_content().split())
        if not text or len(text) > (300 if kind == "text" else 80):
            continue
        if same(field_name, want, read(kind, text)):
            # The innermost element that still holds the value.
            if any(same(field_name, want, read(kind, " ".join(c.text_content().split())))
                   for c in el if isinstance(c.tag, str)):  # fmt: skip
                continue
            for rank, xp in _xpaths_for(el):
                out.append((rank, {"xpath": xp}))
    unique: dict[str, tuple[int, dict[str, Any]]] = {}
    for rank, c in out:
        key = json.dumps(c, sort_keys=True)
        if key not in unique or rank < unique[key][0]:
            unique[key] = (rank, c)
    return [c for _, c in sorted(unique.values(), key=lambda rc: (rc[0], len(rc[1]["xpath"])))][:25]


@dataclass
class Sample:
    url: str
    html: str
    want: Product


#: Share of training pages a locator must agree with. The targets come from
#: the generic extractor, which is sometimes wrong itself (a model reading
#: "44.5K ratings" as 44); the report lists every disagreement for review.
AGREE = 0.75


def _agreement(field_name: str, loc: dict[str, Any], pages: list[tuple[Page, Any]]) -> list[bool]:
    return [same(field_name, getattr(w, field_name), _read_field(p, field_name, loc)) for p, w in pages]


def _read_field(page: Page, field_name: str, loc: dict[str, Any]) -> Any:
    if field_name == "stock":
        raw, _ = page.locate(loc)
        return read("stock", raw)
    return page.value(field_name, loc)


def _quality(field_name: str, loc: dict[str, Any], page: Page) -> tuple[int, int, int]:
    """Tiebreak between equally accurate locators (lower is better): a
    number stored as a number beats one inside a sentence, a stable anchor
    beats a class, and fewer list indices and a shorter path win."""
    raw, _ = page.locate(loc)
    numeric = READ.get(field_name) in ("money", "number", "count")
    if numeric:
        typed = 0 if isinstance(raw, (int, float)) or re.fullmatch(r"\s*[$€£]?\s*[\d,.]+\s*", str(raw)) else 1
    else:
        typed = 0 if len(str(raw)) < 200 else 1
    where = loc.get("path") or loc.get("xpath") or ""
    return typed, where.count("[") - where.count("[@") + ("class" in where) * 3, len(where)


def build(host: str, train: list[Sample], holdout: list[Sample]) -> tuple[Recipe, dict[str, Any]]:
    """For each field, the locator that agrees with the most training pages
    (at least AGREE of them); kept only if it also reads the held-out page
    right. Returns the recipe and a report."""
    pages = [(Page(s.html, s.url), s.want) for s in train]
    held = [(Page(s.html, s.url), s.want) for s in holdout]
    recipe = Recipe(host, _url_pattern([s.url for s in train + holdout]))
    report: dict[str, Any] = {"fields": {}, "dropped": {}}
    for name in LEARN:
        have = [(p, w) for p, w in pages if getattr(w, name) is not None
                and not (name == "stock" and w.stock == "unknown")]  # fmt: skip
        if len(have) < max(2, AGREE * len(pages)):
            continue  # most pages don't show it
        cands: list[dict[str, Any]] = []
        for page, want in have[:3]:
            if name not in ("stock", "condition"):
                cands += _candidates_json(page, name, getattr(want, name))
            cands += _candidates_dom(page, name, getattr(want, name))
        seen: set[str] = set()
        scored = []
        for order, c in enumerate(cands):
            key = json.dumps(c, sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            if name in ("stock", "condition"):
                c = {**c, "read": name}
            hits = _agreement(name, c, have)
            scored.append((-sum(hits), _quality(name, c, have[0][0]), order, c))
        if not scored:
            report["dropped"][name] = "not found on the page"
            continue
        best_hits, _, _, chosen = min(scored, key=lambda x: x[:3])
        if -best_hits < AGREE * len(have):
            report["dropped"][name] = f"best locator agrees with only {-best_hits} of {len(have)} pages"
            continue
        held_ok = _agreement(name, chosen, [(p, w) for p, w in held if getattr(w, name) is not None])
        if held_ok and not all(held_ok):
            report["dropped"][name] = "right on the training pages, wrong on the held-out page"
            continue
        recipe.fields[name] = chosen
        report["fields"][name] = {"agree": f"{-best_hits}/{len(have)}", "held_out": "ok" if held_ok else "not shown"}
    currencies = {w.currency for _, w in pages + held}
    if len(currencies) == 1 and None not in currencies:
        recipe.fields["currency"] = {"const": currencies.pop()}
    return recipe, report


def _url_pattern(urls: list[str]) -> str:
    firsts = {(urlsplit(u).path.strip("/").split("/") or [""])[0] for u in urls}
    first = firsts.pop() if len(firsts) == 1 else ""
    return f"^/{re.escape(first)}/" if first else ""


# ---- the work folder: samples and proposals --------------------------------


def _key(url: str) -> str:
    return hashlib.sha1(url.encode()).hexdigest()[:10]


def save_sample(url: str, html: str, product: Product, page_type: str, work: Path = WORK) -> None:
    """Keep a product page and what the generic steps read from it."""
    if page_type != "product" or product.price is None or not product.name:
        return
    d = work / "samples" / (urlsplit(url).hostname or "unknown")
    d.mkdir(parents=True, exist_ok=True)
    k = _key(url)
    with gzip.open(d / f"{k}.html.gz", "wt") as f:
        f.write(html)
    (d / f"{k}.json").write_text(json.dumps({"url": url, "product": product.to_dict()}, indent=1))


def samples(host: str, work: Path = WORK) -> list[Sample]:
    d = work / "samples" / host
    out = []
    for meta in sorted(d.glob("*.json")):
        data = json.loads(meta.read_text())
        html = gzip.open(meta.with_suffix(".html.gz"), "rt").read()
        out.append(Sample(data["url"], html, Product.from_dict(data["product"])))
    return out


def propose(host: str, work: Path = WORK) -> Path | None:
    """Build a proposal from a site's samples (>= 3): learn on all but the
    last, check on the last. Writes .recipes/proposed/HOST.yaml + .md."""
    got = samples(host, work)
    if len(got) < 3:
        return None
    recipe, report = build(host, got[:-1], got[-1:])
    if not recipe.fields or not set(REQUIRED) <= set(recipe.fields):
        report["result"] = "no usable recipe (price and name are required)"
    recipe.info = {"status": "proposed", "built": date.today().isoformat(), "samples": [s.url for s in got]}
    d = work / "proposed"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{host}.yaml").write_text(recipe.to_yaml())
    (d / f"{host}.md").write_text(render_report(recipe, report, got))
    return d / f"{host}.yaml"


def render_report(recipe: Recipe, report: dict[str, Any], got: list[Sample]) -> str:
    lines = [f"# Recipe proposal: {recipe.host}", "", f"URL pattern: `{recipe.url_pattern or '(any)'}`",
             f"Built from {len(got) - 1} pages, checked on 1 it wasn't built from.", ""]  # fmt: skip
    if report.get("result"):
        lines += [f"**{report['result']}**", ""]
    lines += ["| Field | Locator | " + " | ".join(f"page {i + 1}" for i in range(len(got))) + " |",
              "|---|---|" + "---|" * len(got)]  # fmt: skip
    pages = [Page(s.html, s.url) for s in got]
    for name, loc in recipe.fields.items():
        cells = []
        for page, s in zip(pages, got):
            if name == "currency":
                v, want = loc.get("const"), s.want.currency
            else:
                v, want = _read_field(page, name, loc), getattr(s.want, name)
            mark = "✓" if same(name, want, v) else f"✗ (expected {want!r})"
            cells.append(f"{str(v)[:40]} {mark}")
        agree = report.get("fields", {}).get(name, {}).get("agree", "")
        where = loc.get("xpath") or (f"{loc.get('json')} → {loc.get('path')}" if "json" in loc else f"always {loc.get('const')}")
        lines.append(f"| {name} | `{str(where)[:90]}` {agree} | " + " | ".join(cells) + " |")
    if report.get("dropped"):
        lines += ["", "Not learned:"] + [f"- {k}: {v}" for k, v in report["dropped"].items()]
    lines += ["", "Pages:"] + [f"{i + 1}. {s.url}" for i, s in enumerate(got)]
    return "\n".join(lines) + "\n"


def approve(host: str, work: Path = WORK) -> Path:
    proposal = work / "proposed" / f"{host}.yaml"
    recipe = Recipe.from_yaml(proposal.read_text())
    recipe.info["status"] = "approved"
    recipe.info["reviewed"] = date.today().isoformat()
    PACKAGE_DIR.mkdir(parents=True, exist_ok=True)
    target = PACKAGE_DIR / f"{host}.yaml"
    target.write_text(recipe.to_yaml())
    fixtures = FIXTURES / host
    if fixtures.exists():  # a repair replaces the pages the old recipe was checked on
        shutil.rmtree(fixtures)
    fixtures.mkdir(parents=True, exist_ok=True)
    for s in samples(host, work):
        k = _key(s.url)
        shutil.copy(work / "samples" / host / f"{k}.html.gz", fixtures / f"{k}.html.gz")
        want = {n: getattr(s.want, n) for n in recipe.fields if n != "currency"}
        want["currency"] = s.want.currency
        (fixtures / f"{k}.json").write_text(json.dumps({"url": s.url, "expect": want}, indent=1))
    for suffix in (".yaml", ".md"):
        (work / "proposed" / f"{host}{suffix}").unlink(missing_ok=True)
    (work / "stale" / f"{host}.json").unlink(missing_ok=True)
    return target


def reject(host: str, work: Path = WORK) -> None:
    for suffix in (".yaml", ".md"):
        (work / "proposed" / f"{host}{suffix}").unlink(missing_ok=True)
    (work / "rejected").mkdir(parents=True, exist_ok=True)
    (work / "rejected" / host).write_text(date.today().isoformat())


def propose_ready(work: Path = WORK, approved: Recipes | None = None) -> list[str]:
    """Propose for every site with >= 3 samples and no recipe, proposal or
    rejection yet (stale recipes are proposed again). Returns the hosts."""
    approved = approved or Recipes(work=work)
    made = []
    for d in sorted((work / "samples").glob("*")) if (work / "samples").exists() else []:
        host = d.name
        stale = (work / "stale" / f"{host}.json").exists()
        if (host in approved.by_host and not stale) or (work / "proposed" / f"{host}.yaml").exists():
            continue
        rejected = work / "rejected" / host
        if rejected.exists() and not stale:
            on = date.fromisoformat(rejected.read_text().strip() or date.today().isoformat())
            if (date.today() - on).days < REJECT_DAYS:
                continue
            rejected.unlink()  # a rejection expires: the site may have changed
        if len(list(d.glob("*.json"))) >= 3 and propose(host, work):
            made.append(host)
    return made


# ---- command line ---------------------------------------------------------


def _context(page: Page, loc: dict[str, Any], width: int = 140) -> str:
    """Where a value sits: the text around the element, or the JSON path."""
    if "const" in loc:
        return f"always {loc['const']}"
    raw, el = page.locate(loc)
    if el is None:
        return f"{loc.get('path', '')} = {str(raw)[:80]!r}"
    around = el.getparent() if el.getparent() is not None else el
    text = " ".join(around.text_content().split())
    value = " ".join(str(raw).split())
    i = text.find(value[:30])
    snippet = text[max(0, i - 50): i + len(value) + 50] if i >= 0 else text[:width]
    return f"<{el.tag}> …{snippet[:width]}…"


def _list(work: Path) -> None:
    approved = Recipes(work=work)
    print("Approved:", ", ".join(sorted(approved.by_host)) or "none")
    for kind in ("proposed", "stale", "rejected"):
        d = work / kind
        names = sorted(p.name.removesuffix(".yaml").removesuffix(".json") for p in d.glob("*")
                       if not p.name.endswith(".md")) if d.exists() else []  # fmt: skip
        print(f"{kind.capitalize()}:", ", ".join(names) or "none")
    d = work / "samples"
    counts = {h.name: len(list(h.glob("*.json"))) for h in sorted(d.glob("*"))} if d.exists() else {}
    print("Samples:", ", ".join(f"{h} ({n})" for h, n in counts.items()) or "none")


async def _sample(url: str, extra: int, work: Path) -> None:
    from .compare import PRODUCT_PATH, NO_FOLLOW
    from .config import Settings
    from .ladder import FetchLadder
    from . import llm_extract
    from .productpage import read_product

    host = urlsplit(url).hostname or ""
    first = (urlsplit(url).path.strip("/").split("/") or [""])[0]
    async with FetchLadder(Settings()) as ladder:
        async with llm_extract.client() as llm:
            todo, done = [url], set()
            while todo and len(done) < extra + 1:
                u = todo.pop(0)
                done.add(u)
                f = await ladder.fetch(u)
                if not f.ok:
                    print(f"  {u}: couldn't read it ({f.trace()})")
                    continue
                kind, product, _ = await read_product(f.final_url, f.html, llm=llm)
                saved = kind == "product" and product is not None and product.price is not None
                if saved:
                    save_sample(f.final_url, f.html, product, kind, work)
                print(f"  {'saved' if saved else 'skipped'} ({kind}): {f.final_url}")
                if u == url:  # sibling product pages of the same template
                    root = _tree(f.html)
                    for a in root.xpath("//a[@href]") if root is not None else []:
                        from urllib.parse import urljoin

                        href = urljoin(f.final_url, a.get("href")).split("#")[0]
                        p = urlsplit(href)
                        if (p.hostname == host and href not in done and href not in todo and not NO_FOLLOW.search(href)
                                and PRODUCT_PATH.search(p.path) and p.path.strip("/").split("/")[0] == first):  # fmt: skip
                            todo.append(href)
    print(f"{len(list((work / 'samples' / host).glob('*.json')))} samples for {host}")


def _review(host: str, work: Path, decision: str | None) -> None:
    proposal = work / "proposed" / f"{host}.yaml"
    if not proposal.exists():
        print(f"No proposal for {host}. Build one with: propose {host}")
        return
    recipe = Recipe.from_yaml(proposal.read_text())
    print((work / "proposed" / f"{host}.md").read_text())
    got = samples(host, work)
    if got:
        page = Page(got[0].html, got[0].url)
        print(f"Where each value sits on page 1 ({got[0].url}):")
        for name, loc in recipe.fields.items():
            print(f"  {name:13} {_context(page, loc)}")
    print("\nRecipe:\n" + recipe.to_yaml())
    if decision is None:
        try:
            decision = input("[a]pprove, [r]eject, [s]kip? ").strip().lower()[:1]
        except EOFError:
            decision = "s"
    if decision == "a":
        print(f"Approved: {approve(host, work)} (fixtures in {FIXTURES / host}). Commit when ready.")
    elif decision == "r":
        reject(host, work)
        print(f"Rejected; {host} won't be proposed again for {REJECT_DAYS} days, unless its recipe goes stale.")
    else:
        print("Skipped; the proposal stays.")


def main(argv: list[str] | None = None) -> None:
    import argparse
    import asyncio

    from dotenv import load_dotenv

    load_dotenv(".env")
    ap = argparse.ArgumentParser(prog="python -m chromint_llamaindex.recipes")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    s = sub.add_parser("sample", help="read URL and a few sibling product pages as samples")
    s.add_argument("url")
    s.add_argument("--extra", type=int, default=3, help="sibling pages to add (default 3)")
    sub.add_parser("propose").add_argument("host")
    r = sub.add_parser("review")
    r.add_argument("host")
    g = r.add_mutually_exclusive_group()
    g.add_argument("--approve", action="store_true")
    g.add_argument("--reject", action="store_true")
    args = ap.parse_args(argv)
    if args.cmd == "list":
        _list(WORK)
    elif args.cmd == "sample":
        asyncio.run(_sample(args.url, args.extra, WORK))
    elif args.cmd == "propose":
        out = propose(args.host, WORK)
        print(f"Proposal: {out} (review with: review {args.host})" if out else "Need at least 3 samples (use sample URL).")
    elif args.cmd == "review":
        _review(args.host, WORK, "a" if args.approve else "r" if args.reject else None)


if __name__ == "__main__":
    main()
