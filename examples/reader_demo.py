"""Load a few pages as LlamaIndex Documents and show what came back.

    python examples/reader_demo.py [URL ...]

Goes direct by default; set CHROMINT_USE_PROXY=1 to use CHROMINT_PROXY.
"""

from __future__ import annotations

import asyncio
import sys

from chromint_llamaindex.reader import ChromintWebReader

URLS = [
    "https://www.amazon.com/dp/B09XS7JWHH",
    "https://www.amazon.com/product-reviews/B09XS7JWHH",
    "https://search.brave.com/search?q=sony+wh-1000xm5+price",
    "https://www.etsy.com/search?q=headphone+stand",
    "https://en.wikipedia.org/wiki/Sony_WH-1000XM5",
]


async def main() -> None:
    urls = sys.argv[1:] or URLS
    async with ChromintWebReader() as reader:
        docs = await reader.aload_data(urls)
    for doc in docs:
        m = doc.metadata
        print(f"\n{m['url']}")
        print(f"  via {m['fetched_via']:8} {m['page_kind']:22} {m['seconds']}s   {m['trace']}")
        if m.get("title"):
            print(f"  title: {m['title'][:90]}")
        facts = {k: v for k, v in m.items() if k.startswith("product_")}
        if facts:
            print(f"  product: {facts}")
        print(f"  text ({len(doc.text)} chars): {' '.join(doc.text[:220].split())}")


if __name__ == "__main__":
    asyncio.run(main())
