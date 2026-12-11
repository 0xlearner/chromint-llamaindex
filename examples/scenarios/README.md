# Scenarios: four jobs, one set of tools

Four agents for four jobs people do with product pages on the public web.
They share the same four tools; each has its own system prompt saying
what to fetch, in what order, and what the answer must contain.

| Scenario | For | Asks | README |
|---|---|---|---|
| `procurement` | Buyers for an office or a team | Which product, where, total cost, how reliable | [procurement/](procurement/README.md) |
| `competitor_watch` | Brands and sellers | Where my product stands against competitors on price and sentiment, dated | [competitor_watch/](competitor_watch/README.md) |
| `voice_of_customer` | Product teams | What customers value and what frustrates them, with counts and quotes | [voice_of_customer/](voice_of_customer/README.md) |
| `marketplace` | Buyers, resellers, marketplace analysts | Who sells it, new, refurbished and used, at what prices, which listings look risky | [marketplace/](marketplace/README.md) |

The tools (`src/chromint_llamaindex/tools.py`):

- `compare_product`: finds stores with Brave, reads each store's own
  product page, checks it is the same product, and returns price,
  condition, stock, seller, the cheapest offer from any seller and the
  rating per store.
- `amazon_product`: Amazon's price, buy box, rating and star split, and
  what customers say about each aspect, with mention counts and quotes.
- `web_search`: Brave results, with a store price table when there is one.
- `read_url`: any page as markdown, or a plain statement of why it
  couldn't be read (bot check, sign-in, not found).

Every agent gets the same evidence rules: numbers only from tool results,
URLs only from tool results, unconfirmed matches called unconfirmed, and
gaps stated rather than filled.

## Run one

```
python examples/scenarios/run.py procurement              # its first question
python examples/scenarios/run.py competitor_watch 2       # its second question
python examples/scenarios/run.py marketplace "Map the market for the Steam Deck OLED"
python examples/scenarios/run.py voice_of_customer --save # also keep a transcript
```

It prints each tool call as it happens, then the answer, then how every
page was fetched (HTTP, a replayed session or the browser, and what the
judge made of it). `--save` writes all of that to the scenario's `runs/`
folder. Needs `DEEPSEEK_API_KEY` (the agent's model) and `CODIV_API_KEY`
(the page judge) in `.env`; a browser visit needs a display (`xvfb-run -a`
on a server).

Runs go direct by default. Amazon hides prices outside its delivery area
and some US stores refuse other countries, so for US prices set
`CHROMINT_USE_PROXY=1` with a US `CHROMINT_PROXY`. The runs below did.

## The runs (2026-12-11, US proxy)

| Scenario | Question | Time | Tool calls | Transcript |
|---|---|---|---|---|
| procurement | 25 Logitech MX Master 3S mice for an office | 221 s | 6 | [run](procurement/runs/2026-12-11-we-need-to-buy-25-logitech-mx-master.md) |
| competitor_watch | Sony WH-1000XM5 vs Bose QC Ultra and AirPods Max | 199 s | 9 | [run](competitor_watch/runs/2026-12-11-we-sell-the-sony-wh-1000xm5-take-a.md) |
| voice_of_customer | Instant Pot Duo 7-in-1, for a competing multicooker | 92 s | 7 | [run](voice_of_customer/runs/2026-12-11-what-do-customers-love-and-hate-about-the.md) |
| marketplace | Nintendo Switch OLED, new, refurbished and used | 104 s | 6 | [run](marketplace/runs/2026-12-11-map-the-market-for-the-nintendo-switch-oled.md) |
| procurement | 10 headphones: Sony WH-1000XM5 or Bose QC Ultra | 84 s | 4 | [run](procurement/runs/2026-12-11-for-a-10-person-team-sony-wh-1000xm5.md) ([before the prompt fix](procurement/runs/2026-12-11-for-a-10-person-team-sony-wh-1000xm5-before-prompt-fix.md): 599 s, 33) |
| competitor_watch | Logitech MX Master 3S vs Razer Pro Click V2 | 235 s | 10 | [run](competitor_watch/runs/2026-12-11-we-re-logitech-how-does-the-mx-master.md) |
| voice_of_customer | AirPods Pro 2 vs Galaxy Buds2 Pro, for new earbuds | 195 s | 19 | [run](voice_of_customer/runs/2026-12-11-we-re-building-wireless-earbuds-what-do-buyers.md) |
| marketplace | Apple Watch Series 9 (45mm) across marketplaces | 142 s | 9 | [run](marketplace/runs/2026-12-11-how-is-the-apple-watch-series-9-45mm.md) |

What the runs turned up, besides the answers:

- **A prompt fix.** Told to price only offers sold by the store or the
  brand, the procurement agent searched store by store for 33 calls and
  priced the Sony $1,500 too high. Prompts now ask for the cheapest
  total plus the store-or-brand total from the rows at hand, and work to
  about 12 tool calls; the same question then took 4 calls and 84 s.
- **Two tool fixes.** The agent passed product names to `amazon_product`,
  which fetched the name as a URL and failed three times; the tool now
  says it needs an ASIN or an Amazon URL. Comparisons reached Amazon
  through `/clp/ASIN` landing pages that the Amazon parser can't read,
  so a model read them (and they were saved as recipe samples); they are
  now visited as their `/dp/` product page.
- **The Walmart recipe paid off.** Walmart rows came back with price,
  stock and condition from the recipe, no model call (the transcripts
  saved after the first round include the comparison tables, whose "Read
  from" column shows it).
- **Refusals stay refusals.** Best Buy reset the proxy's connections,
  Target's robots.txt disallows the comparison's paths, eBay search and a
  HubPages article refused even a browser. Each answer says so and works
  with the other sources, rather than summarizing a bot-check page.
- **Same-day caveats.** Prices, stock and ratings are as of the run. The
  numbers in these transcripts are a record, not current prices.
