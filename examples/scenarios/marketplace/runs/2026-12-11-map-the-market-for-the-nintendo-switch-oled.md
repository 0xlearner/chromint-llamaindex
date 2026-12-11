# Marketplace and listing research: 2026-12-11

> Map the market for the Nintendo Switch OLED: who sells it new, refurbished and used, at what prices, and which listings look risky?

Run: `python examples/scenarios/run.py marketplace "…"`, US proxy, 104 s, 6 tool calls.

## Answer

## Nintendo Switch OLED — listings map (US)

| Marketplace / store | Seller | Condition | Price | Stock | Rating (count) | Source |
|---|---|---|---|---|---|---|
| Walmart | Walmart/marketplace | New (white, 64 GB) | $376.90 | In stock | 4.2★ (360) | walmart.com/ip/5260574055 |
| Amazon | Amazon buy box | New (white) | $386.00 | In stock | 4.7★ (40,098) | amazon.com/dp/B098RKWHHZ |
| Nintendo | Nintendo | New | $399.99 | In stock | — | nintendo.com/us/gaming-systems/switch/oled-model/ |
| Target | Target | New (white) | $399.99 | Not stated | 4.68★ (1,411) | target.com/p/-/A-83887639 |
| Target | 3rd-party "Manufacturer Refurbished" | Refurbished | $379.99 | Listed | — | target.com/s/pre+owned+oled+switch |
| Nintendo | Nintendo | Refurbished (white set) | $319.99 | Not shown on page | — | nintendo.com/us/store/hardware/refurbished-switch/ |
| GameStop | GameStop | Refurbished | $259.99 | **Out of stock** | — | gamestop.com/…/11149258.html |
| Back Market | Refurbisher | Refurbished | from $254.00 | Not stated | 4.5★ (250) | backmarket.com/en-us/l/nintendo-switch-oled/… |
| eStarland | eStarland | Refurbished Grade A | $249.95 | Ships 24h | — | estarland.com/…/66917 |
| Woot | Woot | Refurbished Grade A | $229.00 | In stock | — | electronics.woot.com/offers/… |
| eBay | 3rd-party | Used / "Good–Refurbished" | $135–$220 | Not stated | 4.8★ (102) on product page | ebay.com/p/8048191202 |
| GameStop (any seller) | 3rd-party | Not stated | from $259.99 (6 offers) | — | — | compare result |

**Price ladder.** New, first-party/big retailer: $376.90–$399.99. New from a marketplace seller: Amazon shows "from $279.00 (incl. used)" — unconfirmed condition. Refurbished: $229 (Woot) → $249.95 (eStarland) → $254 (Back Market) → $319.99 (Nintendo official) → $379.99 (Target reseller). Used: $135–$220 on eBay, typical units $184–$219.99. Gaps: best refurb is ~39% under the cheapest new; used ~48–64% under.

**Listing quality and risk.**
- Amazon's condition signal is the weak spot: 132 condition mentions, only 44% positive — "Item purchased was not new. Clearly this was a used item."
- eBay listings labelled "Good – Refurbished" and "$189.99 Good" at that price rarely include a warranty statement; one is a Japanese XTJ unit — import/gray-market, plug and region caveats.
- $135 eBay floor is the outlier — assume bare console or parts unit until the listing confirms dock, Joy-Con and warranty.
- The Target reseller asking $379.99 for "Manufacturer Refurbished" is priced above official Nintendo refurb by $60 — value risk, not authenticity risk.
- GameStop's $259.99 refurb is out of stock, and its "any seller" $259.99 offers have no seller rating shown.
- Nintendo's refurb page rendered no prices; $319.99 comes only from the search snippet, so treat it as **unconfirmed**. eBay's refurb search page returned HTTP 403, so no listing-level detail there.

**Buyer:** Woot $229 or Nintendo's $319.99 refurb for warranty peace of mind; new at Walmart $376.90.
**Seller:** certified refurb in the $250–270 band with an explicit warranty is thin — GameStop is sold out there; and no listing cleanly serves "used, complete, tested, warranty" above $220.

## Tool calls

1. `compare_product({"product": "Nintendo Switch OLED"})`
2. `web_search({"query": "Nintendo Switch OLED ebay"})`
3. `amazon_product({"url_or_asin": "B098RKWHHZ"})`
4. `web_search({"query": "Nintendo Switch OLED refurbished used price"})`
5. `read_url({"url": "https://www.nintendo.com/us/store/hardware/refurbished-switch/"})`
6. `read_url({"url": "https://www.ebay.com/shop/nintendo-switch-oled-refurbished?_nkw=nintendo+switch+oled+%28refurbished%29"})`

## How each page was fetched

```
http     content                  8.5s  brave:__data.json
         https://search.brave.com/search?q=Nintendo+Switch+OLED+ebay
compare                          74.3s  
         compare:Nintendo Switch OLED
         Cheapest new, not out of stock, matched: **Walmart** at 376.90 USD.
         - Amazon: "Customers find the Nintendo Switch OLED a great system that is so much fun, with many saying their 
         - Mumba: an article page with no link to the product
         - Flipifyapp: an other page with no link to the product
         - ShopSavvy: an article page with no link to the product
         - PriceCharting: a listing page with no link to the product
         - Nintendo Fandom: an other page with no link to the product
         - Nintendo: a store for another country (GB)
         Used: 11 pages, 2 browser visits, 5.1 MB, 74 s, 10 model reads, 0 match decisions.
         New recipe proposals to review: www.amazon.com (python -m chromint_llamaindex.recipes review HOST).
http     content                  4.8s  http:content
         https://www.amazon.com/dp/B098RKWHHZ
http     content                  8.3s  brave:__data.json
         https://search.brave.com/search?q=Nintendo+Switch+OLED+refurbished+used+price
blocked  access_denied            3.5s  http:access_denied → browser:error
         https://www.ebay.com/shop/nintendo-switch-oled-refurbished?_nkw=nintendo+switch+oled+%28re
http     content                  5.8s  http:content(0.84)
         https://www.nintendo.com/us/store/hardware/refurbished-switch/
```
