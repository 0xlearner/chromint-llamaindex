"""Reading pages: an HTML tree, and numbers as pages print them."""

from __future__ import annotations

import re
from typing import Any

from lxml import etree
from lxml.html import HtmlElement, document_fromstring

_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_THOUSANDS = re.compile(r"(\d+(?:\.\d+)?)\s?[kK]\b")


def html_tree(page: str) -> HtmlElement | None:
    """The page's element tree, or None for an empty or unparsable page."""
    if not page.strip():
        return None
    try:
        return document_fromstring(page)
    except (etree.LxmlError, ValueError):
        return None


def number(value: Any) -> float | None:
    """A number as given, or the first one in its text: "$1,299.99" -> 1299.99."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    m = _NUMBER.search(str(value or ""))
    return float(m.group(0).replace(",", "")) if m else None


def count(value: Any) -> int | None:
    """A count as printed: "12.3K" -> 12300, "1,234 ratings" -> 1234."""
    if m := _THOUSANDS.search(str(value or "")):
        return round(float(m.group(1)) * 1000)
    n = number(value)
    return int(n) if n is not None else None
