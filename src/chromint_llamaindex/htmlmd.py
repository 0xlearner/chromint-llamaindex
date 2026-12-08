"""A whole page as markdown, links kept.

trafilatura extracts an article's main content well, but on listing pages
(search results, category pages, product grids) it drops link-dense blocks as
boilerplate, which are exactly the results: every title is a link. This
renders the whole visible page instead: headings, paragraphs, list items and
table rows on their own lines, links as `[text](absolute URL)`; scripts,
styles, forms' controls, hidden elements, navigation and footers left out.
"""

from __future__ import annotations

import re
from urllib.parse import urljoin

from lxml import etree, html

#: Never rendered (with their content).
SKIP = {
    "script", "style", "noscript", "template", "svg", "canvas", "iframe", "object",
    "embed", "head", "title", "meta", "link", "button", "input", "select", "option",
    "textarea", "label", "nav", "footer", "dialog", "map", "audio", "video", "picture",
    "source", "img",
}  # fmt: skip
#: Elements that start and end a line.
BLOCK = {
    "address", "article", "aside", "blockquote", "body", "dd", "details", "div", "dl",
    "dt", "fieldset", "figcaption", "figure", "form", "header", "hr", "html", "li",
    "main", "ol", "p", "pre", "section", "summary", "table", "tbody", "thead", "tfoot",
    "tr", "ul", "h1", "h2", "h3", "h4", "h5", "h6",
}  # fmt: skip
HEADINGS = {f"h{n}": "#" * n + " " for n in range(1, 7)}
_SPACE = re.compile(r"\s+")
#: A space put between two elements before punctuation (", 120 Hz").
_BEFORE_PUNCTUATION = re.compile(r"\s+([,.;:!?)])")


def _hidden(element: etree._Element) -> bool:
    if element.get("hidden") is not None or element.get("aria-hidden") == "true":
        return True
    style = (element.get("style") or "").replace(" ", "").lower()
    return "display:none" in style or "visibility:hidden" in style


def _text(element: etree._Element) -> str:
    """An element's visible text on one line (for link texts)."""
    parts: list[str] = []

    def walk(node: etree._Element) -> None:
        if not isinstance(node.tag, str) or node.tag in SKIP or _hidden(node):
            return
        if node.text:
            parts.append(node.text)
        for child in node:
            walk(child)
            if child.tail:
                parts.append(child.tail)

    walk(element)
    return _SPACE.sub(" ", " ".join(parts)).strip()


LINK_TEXT = re.compile(r"\[([^\]]+)\]\(")


def link_texts(markdown: str) -> list[str]:
    """The texts of `markdown`'s links that have two words or more (titles,
    not icons or "more")."""
    return [text for text in LINK_TEXT.findall(markdown) if len(text.split()) >= 2]


def render(page: str, url: str, links: bool = True) -> str:
    """`page` (HTML) as markdown (`links`) or plain text, one block per line."""
    try:
        root = html.document_fromstring(page)
    except (etree.ParserError, ValueError):
        return ""
    lines: list[str] = []
    current: list[str] = []

    def flush(prefix: str = "") -> None:
        line = _BEFORE_PUNCTUATION.sub(r"\1", _SPACE.sub(" ", "".join(current))).strip()
        current.clear()
        if line:
            lines.append(prefix + line)

    def inline(text: str | None) -> None:
        if text:
            current.append(text)

    def walk(node: etree._Element, in_main: bool) -> None:
        tag = node.tag if isinstance(node.tag, str) else ""
        if not tag or tag in SKIP or _hidden(node):
            return
        if tag == "header" and not in_main:
            return  # the site header; an article's own header is kept
        in_main = in_main or tag in ("main", "article")
        if tag == "br":
            flush()
            return
        if tag == "a" and links and node.get("href"):
            href = node.get("href", "")
            text = _text(node)
            if text and not href.startswith(("javascript:", "#")):
                current.append(f" [{text}]({urljoin(url, href)}) ")
            elif text:
                current.append(f" {text} ")
            return
        block = tag in BLOCK
        if block:
            flush()
        if tag in ("td", "th"):
            current.append(" | " if current else "")
        inline(node.text)
        joined = False  # the previous child was an element with no text after it
        for child in node:
            if joined and current and not current[-1][-1:].isspace():
                current.append(" ")  # <span>ab</span><span>9 €</span> reads "ab 9 €"
            walk(child, in_main)
            inline(child.tail)
            joined = isinstance(child.tag, str) and not (child.tail or "").strip()
        if block:
            prefix = HEADINGS.get(tag, "- " if tag == "li" else "")
            flush(prefix)

    body = root.find("body")
    walk(body if body is not None else root, False)
    # Drop immediate repeats (the same text in a mobile and a desktop variant).
    out: list[str] = []
    for line in lines:
        if not out or out[-1] != line:
            out.append(line)
    return "\n\n".join(out)


__all__ = ["link_texts", "render"]
