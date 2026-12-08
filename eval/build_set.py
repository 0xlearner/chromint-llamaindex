"""Build the eval URL set: diverse hosts from Brave, three probes per host,
plus curated edge cases. Writes eval/data/urls.jsonl.

    python eval/build_set.py

Probes per host, oversampling what rules get wrong:
  result  - a page Brave ranked for a query (mostly real content)
  missing - a made-up path (404s, and "soft 404s" served with status 200)
  login   - /login (sign-in walls, often status 200, or redirects/404s)
"""

from __future__ import annotations

import asyncio
import json
import random
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from chromint_llamaindex.sites.brave import BraveBlocked, BraveSearch

OUT = Path(__file__).parent / "data" / "urls.jsonl"
QUERIES = [
    "noise cancelling headphones review", "best budget laptop 2026", "running shoes sale",
    "python asyncio tutorial", "kubernetes ingress documentation", "rust borrow checker explained",
    "federal student aid application", "passport renewal online", "property tax assessment lookup",
    "chicken tikka masala recipe", "sourdough starter guide", "vegan protein sources",
    "cheap flights to lisbon", "hotels near times square", "national park camping reservations",
    "apartments for rent austin", "home mortgage rates today", "used cars under 10000",
    "software engineer jobs remote", "nursing jobs texas", "resume template free",
    "stock market news today", "bitcoin price chart", "high yield savings account",
    "premier league results", "nba standings", "marathon training plan",
    "symptoms of vitamin d deficiency", "how to lower blood pressure", "dentist near me reviews",
    "climate change report 2026", "local election results", "city council meeting agenda",
    "open source project management tool", "crm software pricing", "password manager comparison",
    "diy bookshelf plans", "houseplant care tips", "best coffee grinder",
    "online course machine learning", "university admissions requirements", "public library ebooks",
    "concert tickets", "movie showtimes", "streaming service comparison",
    "car insurance quote", "weather forecast boston", "flight status tracker",
    "forum discussion mechanical keyboards", "photography tips beginners", "wedding venue ideas",
]
#: Hosts left out on purpose: search engines and Brave itself.
SKIP = {"search.brave.com", "www.google.com", "www.bing.com", "duckduckgo.com"}
#: Known edge cases: app shells, social sign-in walls, bot-protected sites.
CURATED = [
    ("https://open.spotify.com/", "curated"), ("https://app.slack.com/client", "curated"),
    ("https://web.whatsapp.com/", "curated"), ("https://www.figma.com/files", "curated"),
    ("https://discord.com/app", "curated"), ("https://app.netlify.com/", "curated"),
    ("https://www.linkedin.com/in/williamhgates", "curated"), ("https://www.instagram.com/natgeo/", "curated"),
    ("https://www.facebook.com/nasa", "curated"), ("https://x.com/nasa", "curated"),
    ("https://www.reddit.com/r/headphones/", "curated"), ("https://www.glassdoor.com/Reviews/index.htm", "curated"),
    ("https://www.indeed.com/jobs?q=nurse", "curated"), ("https://www.ticketmaster.com/", "curated"),
    ("https://www.nike.com/w/mens-shoes", "curated"), ("https://stockx.com/sneakers", "curated"),
    ("https://www.etsy.com/search?q=headphone+stand", "curated"), ("https://camelcamelcamel.com/product/B09XS7JWHH", "curated"),
    ("https://www.bestbuy.com/site/searchpage.jsp?st=headphones", "curated"), ("https://www.amazon.com/product-reviews/B09XS7JWHH", "curated"),
    ("https://www.amazon.com/dp/B09XS7JWHH", "curated"), ("https://www.zillow.com/homes/for_sale/Austin,-TX_rb/", "curated"),
    ("https://www.walmart.com/search?q=headphones", "curated"), ("https://www.nytimes.com/section/technology", "curated"),
    ("https://www.wsj.com/tech", "curated"), ("https://medium.com/", "curated"),
    ("https://www.quora.com/What-are-the-best-headphones", "curated"), ("https://www.pinterest.com/ideas/", "curated"),
    ("https://www.tiktok.com/@nasa", "curated"), ("https://www.youtube.com/@NASA", "curated"),
    ("https://example.com/", "curated"), ("https://httpbin.org/status/503", "curated"),
    ("https://httpbin.org/status/500", "curated"), ("https://httpbin.org/status/429", "curated"),
]  # fmt: skip


async def main() -> None:
    brave = BraveSearch()
    hosts: dict[str, str] = {}  # host -> one result URL
    for q in QUERIES:
        try:
            page = await brave.search(q)
        except BraveBlocked as exc:
            print("blocked:", q, exc)
            continue
        for r in page.results:
            host = urlsplit(r.url or "").hostname
            if r.url and host and host not in SKIP and host not in hosts:
                hosts[host] = r.url
        print(f"{q!r}: {len(hosts)} hosts", flush=True)
        await asyncio.sleep(random.uniform(0.8, 1.6))  # be gentle with Brave too
    # A seeded sample keeps the set at a few hundred responses.
    sample = sorted(random.Random(7).sample(sorted(hosts), min(150, len(hosts))))
    rows = []
    for host, url in ((h, hosts[h]) for h in sample):
        rows.append({"url": url, "stratum": "result"})
        rows.append({"url": f"https://{host}/{secrets.token_hex(4)}-page-that-does-not-exist", "stratum": "missing"})
        rows.append({"url": f"https://{host}/login", "stratum": "login"})
    rows += [{"url": u, "stratum": s} for u, s in CURATED]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")
    counts = {s: sum(r["stratum"] == s for r in rows) for s in ("result", "missing", "login", "curated")}
    print(f"{len(rows)} URLs over {len(hosts)} hosts: {counts}")


if __name__ == "__main__":
    asyncio.run(main())
