"""A response body as text an LLM can read (adapted from chromint-mcp)."""

from __future__ import annotations

import json
import logging
import re

import trafilatura

from . import htmlmd

# trafilatura logs every empty or odd page at WARNING/ERROR.
logging.getLogger("trafilatura").setLevel(logging.CRITICAL)

#: A page with this many titled links (two words or more) ...
LISTING_LINKS = 10
#: ... whose extract keeps less than this share of their text is a listing.
LISTING_KEPT = 0.25

_SPACE = re.compile(r"\s+")


def media_type(content_type: str | None) -> str:
    return (content_type or "").split(";", 1)[0].strip().lower()


def is_html(content_type: str | None, text: str) -> bool:
    kind = media_type(content_type)
    return "html" in kind or (not kind and "<html" in text[:2000].lower())


def to_markdown(text: str, content_type: str | None, url: str) -> str:
    """HTML as markdown (main content, or the whole page for listings and app
    shells); JSON pretty-printed; anything else as is."""
    kind = media_type(content_type)
    if kind == "application/json" or kind.endswith("+json"):
        try:
            return json.dumps(json.loads(text), indent=2, ensure_ascii=False)
        except ValueError:
            return text
    if not is_html(content_type, text):
        return text
    extracted = trafilatura.extract(
        text,
        url=url,
        output_format="markdown",
        include_links=True,
        include_tables=True,
        favor_recall=True,
    )
    whole = htmlmd.render(text, url)
    if not extracted or is_listing(extracted, whole) or len(whole) > 3 * len(extracted):
        return whole
    return extracted


def is_listing(extracted: str, whole: str) -> bool:
    """Whether the page's titled links (results, products) mostly didn't make
    it into the extract."""
    texts = htmlmd.link_texts(whole)
    if len(texts) < LISTING_LINKS:
        return False
    flat = _SPACE.sub(" ", extracted.replace("\\", ""))
    kept = sum(len(t) for t in texts if t in flat)
    return kept < LISTING_KEPT * sum(map(len, texts))
