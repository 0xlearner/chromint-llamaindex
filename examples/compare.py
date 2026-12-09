"""Compare one product across stores.

    python examples/compare.py "Sony WH-1000XM5"
    python examples/compare.py B0CCZ26B5V --stores 6 --browser 2
    CHROMINT_USE_PROXY=1 xvfb-run -a python examples/compare.py "Logitech MX Master 3S"
"""

import argparse
import asyncio

from dotenv import load_dotenv

from chromint_llamaindex.compare import Budget, Comparison
from chromint_llamaindex.config import Settings


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("product", help="a name with its model, an Amazon ASIN, or a product URL")
    ap.add_argument("--stores", type=int, default=8)
    ap.add_argument("--pages", type=int, default=3, help="pages per store")
    ap.add_argument("--browser", type=int, default=3, help="browser visits for the whole run")
    ap.add_argument("--seconds", type=float, default=180)
    ap.add_argument("--country", default="us", help="stores for this country (us, gb, pk, ...)")
    ap.add_argument("--color")
    ap.add_argument("--size", help="clothing, shoe or screen size")
    ap.add_argument("--capacity", help="storage or volume, e.g. 256GB, 6 quart")
    a = ap.parse_args()
    budget = Budget(max_stores=a.stores, pages_per_store=a.pages, max_browser=a.browser, seconds=a.seconds)
    async with Comparison(Settings(), budget, country=a.country) as c:
        result = await c.run(a.product, color=a.color, size=a.size, capacity=a.capacity)
    print(result.to_markdown())


if __name__ == "__main__":
    load_dotenv()
    asyncio.run(main())
