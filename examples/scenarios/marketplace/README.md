# Marketplace and listing research

For buyers, resellers and marketplace analysts: who sells a product, in
what condition, at what price, and which listings look risky. It maps
the market from new at the brand down to used on eBay.

```
python examples/scenarios/run.py marketplace     # Nintendo Switch OLED
python examples/scenarios/run.py marketplace 2   # Apple Watch Series 9 (45mm)
```

Other questions that fit: "Where is the Steam Deck OLED sold refurbished,
and is any listing too cheap to trust?", "Who resells the Dyson V15
Detect, and how far under Dyson's price?"

## What the agent does

1. `compare_product`: each store's own product page, with the main seller
   and the cheapest offer from any seller, condition, stock and rating.
2. `amazon_product`: the buy-box seller, the number of other offers ("New
   & Used (N) from $X"), and what customers say about condition or
   authenticity.
3. `web_search` for eBay, used and refurbished listings, and `read_url` on
   one or two listing pages from the results.

The answer: a listings table (seller type, condition, price, stock,
rating, source), the price ladder from new at the brand to used, listing
quality and risk signals, the best trustworthy offer for a buyer and the
gaps a seller could fill.

## Run: Nintendo Switch OLED (2026-12-11)

[Full transcript](runs/2026-12-11-map-the-market-for-the-nintendo-switch-oled.md),
104 s, 6 tool calls, through a US proxy.

- **The ladder:** new $376.90 (Walmart) to $399.99 (Nintendo, Target);
  refurbished $229 (Woot) to $319.99 (Nintendo) and $379.99 (a Target
  marketplace seller); used $135 to $220 on eBay.
- **Risks it named:** Amazon's condition aspect at 44% positive of 132
  ("Clearly this was a used item"), a Japanese import unit on eBay, a
  $135 eBay floor that is probably a bare console, a Target reseller
  charging $60 over Nintendo's own refurb.
- **For a buyer:** Woot's $229 refurb, or Nintendo's $319.99 for its
  warranty. **For a seller:** certified refurbs at $250 to $270 with a
  warranty (GameStop sold out there).
- **What it marked unconfirmed:** Nintendo's refurb page showed no price,
  so its $319.99 comes from a search snippet. eBay's search page refused
  the request, so eBay prices come from Brave's results, not listings.

How the pages came in: one comparison (11 pages, 2 browser visits, 74 s;
Walmart's price and stock from its recipe), Amazon's listing over HTTP,
two Brave searches and Nintendo's refurb page.

**What went wrong first:** the comparison reached Amazon through a
`/clp/ASIN` landing page that the Amazon parser can't read, so a model
read it, and three such pages were saved as samples for an Amazon recipe
(proposed for review). Those URLs now go to the `/dp/` product page,
which the Amazon parser reads exactly; reject that proposal
(`recipes review www.amazon.com`, then `r`).

## Run: Apple Watch Series 9, 45mm (2026-12-11)

[Full transcript](runs/2026-12-11-how-is-the-apple-watch-series-9-45mm.md),
142 s, 9 tool calls, through a US proxy.

- **The ladder:** new $424.49 (Staples, an unconfirmed match) and $319
  (an eBay Buy It Now); Apple's certified refurb $239, out of stock; used
  $169 to $199.99 on eBay; Amazon's buy box $278.85, used only.
- **Risks it named:** a $132.50 "Brand New" eBay listing $187 under every
  other new offer, an Amazon listing that reads as new but sells used
  units only (and above eBay's used prices), a 2-review Staples listing,
  and a Walmart "Restored" seller rated 3.7★.
- **Gaps:** eBay item pages refused (HTTP 403), so eBay prices come from
  search results; most store pages in the comparison were unconfirmed
  matches.

Why so many unconfirmed rows: the agent passed "45mm" as `capacity`
(storage or volume) rather than `size`, so the comparison looked for the
wrong variant. The prompts now say which is which.
