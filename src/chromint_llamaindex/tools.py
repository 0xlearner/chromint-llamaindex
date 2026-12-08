"""Agent tools on one shared reader, and a ready-made value-comparison agent.

    async with ChromintWebReader() as reader:
        agent = value_agent(reader)
        answer = await agent.run(user_msg="Is the Sony WH-1000XM5 good value?")
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from urllib.parse import quote_plus, urlsplit

from llama_index.core.agent.workflow import FunctionAgent
from llama_index.core.llms import LLM
from llama_index.core.schema import Document
from llama_index.core.tools import FunctionTool

from .reader import ChromintWebReader

#: Characters of a page handed to the LLM per read.
MAX_CHARS = 8_000
_ASIN = re.compile(r"^[A-Z0-9]{10}$")
_LINK = re.compile(r"\]\((https?://[^)\s]{100,})\)")


def shorten_links(markdown: str) -> str:
    """Tracking links (ad redirects, long query strings) cost tokens and tell
    the LLM nothing: keep host and path only."""

    def short(m: re.Match[str]) -> str:
        parts = urlsplit(m.group(1))
        return f"]({parts.scheme}://{parts.netloc}{parts.path[:80]})"

    return _LINK.sub(short, markdown)


def deepseek(model: str | None = None) -> LLM:
    from llama_index.llms.deepseek import DeepSeek

    return DeepSeek(
        model=model or os.environ.get("DEEPSEEK_MODEL", "deepseek-flash"),
        # Newer model names aren't in llama-index's built-in list.
        is_function_calling_model=True,
        context_window=1_000_000,
        temperature=0.2,
    )


@dataclass
class ToolLog:
    """Every Document the tools produced, for the fetch trace."""

    docs: list[Document] = field(default_factory=list)


def make_tools(reader: ChromintWebReader, log: ToolLog | None = None) -> list[FunctionTool]:
    log = log if log is not None else ToolLog()

    async def fetch(url: str) -> Document:
        doc = (await reader.aload_data(url))[0]
        log.docs.append(doc)
        return doc

    def render(doc: Document, max_chars: int = MAX_CHARS) -> str:
        m = doc.metadata
        head = f"[{m['url']} | fetched via {m['fetched_via']} | {m.get('seconds', '?')}s]"
        text = shorten_links(doc.text)
        if len(text) > max_chars:
            text = text[:max_chars] + f"\n\n[... cut at {max_chars} of {len(doc.text)} characters]"
        return f"{head}\n{text}"

    async def web_search(query: str) -> str:
        """Search the web with Brave Search. Returns ~20 results (title, URL,
        snippet), and a table of store prices and ratings when the results
        include shop pages. Use it to find where a product is sold and for
        how much, and to find review articles."""
        return render(await fetch(f"https://search.brave.com/search?q={quote_plus(query)}"), 12_000)

    async def read_url(url: str) -> str:
        """Read a web page (a store, a review article, any page) as markdown.
        Pages behind anti-bot walls are fetched with a real browser when
        needed. If the page can't be read, the result says why (bot check,
        sign-in page, not found): don't retry the same URL."""
        return render(await fetch(url))

    async def amazon_product(url_or_asin: str) -> str:
        """Amazon.com product facts for an ASIN or amazon.com product URL:
        price, star rating with the 5-to-1-star histogram, Amazon's
        AI-generated 'Customers say' summary, and what customers say about
        each aspect (quality, sound, comfort, value for money, durability...)
        with positive/negative mention counts and review quotes. Full review
        pages need a sign-in; this is the review data available."""
        value = url_or_asin.strip()
        url = f"https://www.amazon.com/dp/{value}" if _ASIN.match(value) else value
        return render(await fetch(url))

    return [
        FunctionTool.from_defaults(async_fn=web_search),
        FunctionTool.from_defaults(async_fn=read_url),
        FunctionTool.from_defaults(async_fn=amazon_product),
    ]


VALUE_PROMPT = """\
You are a careful shopping analyst. You judge whether a product is good value
right now, from evidence you fetch with your tools, never from memory.

Work like this:
1. amazon_product: the Amazon listing (find the ASIN or URL with web_search
   if you don't have it). Note the price, stock, condition (a used-only
   buy box means that price is for a used unit), the rating and its
   histogram, and the aspects customers praise or complain about.
2. web_search "<product> price": the stores table gives each store's rank in
   the results, price, stock (when stated) and rating. Read a store page
   only if a price is missing.
3. One expert review: web_search "<product> review", then read_url on one
   review article from those results, for durability and competitors.

Only read URLs that appeared in your tool results. Never guess or build a
URL yourself. If a page can't be read, pick another result instead.

Then answer with:
- A price table: store, search rank, price, stock, rating, source URL. Say
  which is lowest and whether the top-ranked store is also the cheapest.
- Amazon ratings: average, count, star split, and the aspects with the
  share of positive mentions (e.g. "Value for money: 42% positive of 847").
- Strengths and weaknesses, citing the evidence (aspect counts, quotes).
- A verdict: good value or not at today's prices, at what price it would
  be, and who should buy it.
Say plainly when data is missing (e.g. "Amazon hid its price for this
delivery location") instead of guessing. Keep it under about 400 words.
"""


def value_agent(reader: ChromintWebReader, llm: LLM | None = None, log: ToolLog | None = None) -> FunctionAgent:
    return FunctionAgent(
        name="value_analyst",
        description="Compares prices and reviews to judge a product's value.",
        tools=make_tools(reader, log),
        llm=llm or deepseek(),
        system_prompt=VALUE_PROMPT,
    )
