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

from .compare import Budget, Comparison
from .reader import HIDDEN_KEYS, ChromintWebReader
from .sites import amazon

#: Characters of a page handed to the LLM per read.
MAX_CHARS = 8_000
#: Pages read over HTTP that nothing has compared with a browser, the
#: page's or its template's, may lack what JavaScript fills in later.
UNCHECKED = ("[Read without a browser and not checked against one: parts a page fills in "
             "with JavaScript (tables, scores, prices, listings) may be missing. If what you "
             "need isn't here, call read_url(url, render=True).]")
PARTIAL = ("[Read without a browser, and the page looks partly rendered: parts it fills in "
           "with JavaScript are probably missing. If what you need isn't here, call "
           "read_url(url, render=True).]")


def completeness_note(metadata: dict) -> str | None:
    """What the agent should know about how complete a page it read is."""
    if metadata.get("blocked") or metadata.get("fetched_via") not in ("http", "replay"):
        return None
    if metadata.get("parser"):  # a site parser or recipe reads the data itself
        return None
    if metadata.get("partial"):
        return PARTIAL
    if metadata.get("completeness") == "unchecked":
        return UNCHECKED
    return None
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


def fetch_trace(log: ToolLog) -> list[str]:
    """How each page behind an answer was fetched, and what happened inside
    each comparison: one or two lines per Document."""
    lines = []
    for doc in log.docs:
        m = doc.metadata
        lines.append(f"{m['fetched_via']:8} {m.get('page_kind', ''):22} {m.get('seconds', '?'):>5}s  "
                     f"{m.get('trace', '')}")
        lines.append(f"         {m['url'][:90]}")
        if m["fetched_via"] == "compare":
            lines += [f"         {line[:110]}" for line in doc.text.splitlines()
                      if line.startswith(("Used:", "Stopped", "- ", "Cheapest", "New recipe"))]
    return lines


def make_tools(
    reader: ChromintWebReader, log: ToolLog | None = None, budget: Budget | None = None
) -> list[FunctionTool]:
    log = log if log is not None else ToolLog()

    async def fetch(url: str, render: bool = False) -> Document:
        doc = (await (reader.aload_data(url, render=True) if render else reader.aload_data(url)))[0]
        log.docs.append(doc)
        return doc

    def render_doc(doc: Document, max_chars: int = MAX_CHARS) -> str:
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
        return render_doc(await fetch(f"https://search.brave.com/search?q={quote_plus(query)}"), 12_000)

    async def read_url(url: str, render: bool = False) -> str:
        """Read a web page (a store, a review article, any page) as markdown.
        Pages behind anti-bot walls are fetched with a real browser when
        needed. If the page can't be read, the result says why (bot check,
        sign-in page, not found): don't retry the same URL. render=True also
        loads the page in a real browser and keeps the fuller version: use
        it when a result says parts may be missing and what you need isn't
        there (it takes 10-20 s more). It adds nothing to a page already
        "fetched via browser": text drawn as images (logos, crests) isn't
        in any version of the page."""
        doc = await fetch(url, render)
        note = completeness_note(doc.metadata)
        return render_doc(doc) + (f"\n\n{note}" if note else "")

    async def amazon_product(url_or_asin: str) -> str:
        """Amazon.com product facts for an ASIN or amazon.com product URL:
        price, star rating with the 5-to-1-star histogram, Amazon's
        AI-generated 'Customers say' summary, and what customers say about
        each aspect (quality, sound, comfort, value for money, durability...)
        with positive/negative mention counts and review quotes. Full review
        pages need a sign-in; this is the review data available."""
        url = amazon.asin_url(url_or_asin)
        if url is None and not url_or_asin.strip().startswith(("http://", "https://")):
            return (f"{url_or_asin!r} is not an ASIN or an amazon.com URL. Find the product's "
                    "Amazon page first (web_search \"<product> amazon\", or compare_product's "
                    "Amazon row) and pass its ASIN or URL.")
        return render_doc(await fetch(url or url_or_asin.strip()))

    async def compare_product(product: str, color: str = "", size: str = "", capacity: str = "") -> str:
        """Compare one product across stores: finds stores with Brave, reads
        each store's product page (following at most a couple of links to
        reach it), checks it is the same product (by GTIN/MPN or brand and
        model number), and returns a table of price, condition, stock,
        rating and seller per store, with the cheapest matched new offer.
        `product` is a product name with its model ("Sony WH-1000XM5"), an
        Amazon ASIN, or a product page URL. For one variant, pass color,
        size (clothing, shoe or screen size) and/or capacity (storage or
        volume, e.g. "256GB", "6 quart"), or put them in the name; each row
        then says whether it's that variant, and the cheapest is picked
        among those. Takes up to three minutes."""
        async with Comparison(reader.settings, budget, ladder=reader.ladder()) as c:
            result = await c.run(product, color=color or None, size=size or None, capacity=capacity or None)
        doc = Document(id_=f"compare:{product}", text=result.to_markdown(),
                       metadata={"url": f"compare:{product}", "fetched_via": "compare",
                                 "seconds": round(result.used.get("seconds", 0), 1), **result.metadata()},
                       excluded_llm_metadata_keys=HIDDEN_KEYS)
        log.docs.append(doc)
        return render_doc(doc, 12_000)

    return [
        FunctionTool.from_defaults(async_fn=compare_product),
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
2. compare_product "<brand> <model>": reads each store's own product page
   and returns price, condition, stock, rating and seller per store, with
   how sure the product match is. Use only rows matched exact or likely
   for prices; mention unsure rows as unconfirmed. If it finds few stores,
   web_search "<product> price" also shows Brave's store prices.
3. One expert review: web_search "<product> review", then read_url on one
   review article from those results, for durability and competitors.

Only read URLs that appeared in your tool results. Never guess or build a
URL yourself. If a page can't be read, pick another result instead.

Then answer with:
- A price table: store, price, condition, stock, rating, source URL, from
  compare_product. Say which matched new offer is lowest.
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
