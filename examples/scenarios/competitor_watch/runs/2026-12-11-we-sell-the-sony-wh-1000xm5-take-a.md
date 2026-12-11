# Competitor price and sentiment watch: 2026-12-11

> We sell the Sony WH-1000XM5. Take a snapshot of how it stands against the Bose QuietComfort Ultra headphones and the Apple AirPods Max on price and sentiment.

Run: `python examples/scenarios/run.py competitor_watch "…"`, US proxy, 199 s, 9 tool calls.

## Answer

## Snapshot — 2026-12-11

| Product | Lowest matched new price (store) | Amazon price | Store spread (matched, new) | Amazon rating (count) | 1★ share | Best aspect | Worst aspect |
|---|---|---|---|---|---|---|---|
| Sony WH-1000XM5 | $248.00 (Amazon) | $248.00 (list $399.99) | $248–$298 (Walmart; Sony.com $198 **out of stock**) | 4.2★ (20,513) | 11% | Noise cancelling 72% of 1,291 | **Durability 22% of 737** (hinge 31% of 517) |
| Bose QuietComfort Ultra | $269.99 (Amazon) | $269.99 | $269.99–$449.99 (Verizon, out of stock) | 4.2★ (10,323) | 11% | Noise cancelling 83% of 576 | Value 34% of 393 |
| Apple AirPods Max | $429.00 (Walmart, seller 6AVE) | **used only** $351.75 (Adorama) — no new offer | $429–$549 (Walmart blue, Verizon, The Mac Index) | 4.5★ (8,259) | 6% | Noise cancelling 87% of 314 | Value 44% of 431 |

Unread: Best Buy (connection failed), Target (robots/blocked), Bose.com (js_shell), Apple store page (no price). Woot $199.99 and Costco $449.99 on Bose are **unconfirmed** (unsure matches), both out of stock.

## Price position
- **We are the cheapest of the three on Amazon:** $248 vs Bose $269.99 (−$21.99) and Apple new $429 (−$181).
- **Store pricing us above a competitor:** Walmart's XM5 ($298) is $28.01 *more* than Amazon's Bose QuietComfort Ultra; Sony.com lists us at $198 but is out of stock — $50 below our own Amazon offer if it restocks.
- **Marketplace undercut:** Amazon shows "from $199.99 (incl. used)" on our listing, $48.01 under the $248 main offer. Bose has the same pattern ($214.99 vs $269.99), Apple's buy box is itself a used Adorama offer, $77.25 under Walmart's new $429.

## Sentiment position
- **We trail both on noise cancelling:** 72% of 1,291 vs Bose 83% of 576, Apple 87% of 314 — though we own 2.2× Bose's mention volume.
- **We trail Bose on sound quality** (71% of 2,779 vs 82% of 818) and **comfort** (62% of 979 vs 74% of 497; Apple 66% of 306).
- **We lead on value** vs Bose (42% of 844 vs 34% of 393) but trail Apple (44% of 431); we lead Bose on connectivity (45% of 671 vs 37% of 407) yet trail Apple (53% of 209).
- **Durability is the real gap:** 22% of 737 vs Bose reliability 38% of 370 and Apple durability 54% of 307. "Garbage, hinge broke from me picking it up less than 8 months after I bought it and warranty won't replace it" / "The xm5s have a hinge defect and they WILL fail in 12 months or sooner."

## Watch next week
1. **Durability share at 22% of 737** — if it drops again, expect the 1★ share (11%) to move above Bose's 11%.
2. **The $199.99 marketplace floor vs our $248** — a $48.01 gap; if third-party stock deepens, our buy-box price is the story, not the rating.
3. **Bose at $269.99 (200+ bought/month, "only 7 left")** — a $21.99 gap is thin given their 83%-of-576 ANC score; a Bose price cut would erase our only clear advantage.

## Tool calls

1. `amazon_product({"url_or_asin": "Sony WH-1000XM5"})`
2. `amazon_product({"url_or_asin": "Bose QuietComfort Ultra headphones"})`
3. `amazon_product({"url_or_asin": "Apple AirPods Max"})`
4. `compare_product({"product": "Sony WH-1000XM5"})`
5. `compare_product({"product": "Bose QuietComfort Ultra headphones"})`
6. `compare_product({"product": "Apple AirPods Max"})`
7. `amazon_product({"url_or_asin": "B09XS7JWHH"})`
8. `amazon_product({"url_or_asin": "B0CCZ1L489"})`
9. `amazon_product({"url_or_asin": "B08PZHYWJS"})`

## How each page was fetched

```
blocked  error                    3.0s  http:error → browser:error
         Sony WH-1000XM5
blocked  error                    0.8s  http:error → browser:error
         Bose QuietComfort Ultra headphones
blocked  error                    1.5s  http:error → browser:error
         Apple AirPods Max
compare                          46.0s  
         compare:Bose QuietComfort Ultra headphones
         Cheapest new, not out of stock, matched: **Amazon** at 269.99 USD.
         - Amazon: "Customers find these headphones fantastic in quality, with good sound, excellent noise canceling, a
         - Bose: couldn't read it (js_shell; http:js_shell(0.02) → browser:error)
         - Best Buy: connection failed (HttpError: error sending request for uri (https://www.bestbuy.com/product/bose-
         - Target: robots.txt disallows it
         - Adorama: couldn't read it (access_denied; http:access_denied → browser:error)
         - MIS RYOUM: an article page with no link to the product
         Used: 11 pages, 0 browser visits, 5.9 MB, 46 s, 5 model reads, 3 match decisions.
         New recipe proposals to review: www.verizon.com (python -m chromint_llamaindex.recipes review HOST).
compare                         125.2s  
         compare:Apple AirPods Max
         Cheapest new, not out of stock, matched: **Walmart** at 429.00 USD.
         - Amazon: 5★ 81% · 4★ 8% · 3★ 3% · 2★ 2% · 1★ 6% "Great sound, phenomenal noise cancellation. Pricey but worth
         - Flipifyapp: an article page with no link to the product
         - AppleInsider: a listing page with no link to the product
         - Best Buy: connection failed (HttpError: error sending request for uri (https://www.bestbuy.com/product/apple
         - Apple: a product page with no price or stock on it
         - Apple Support: an other page with no link to the product
         - OpenTheRank: an other page with no link to the product
         - Target: a product page with no price or stock on it
         - Variety: connection failed (TimeoutError: error sending request for uri (https://www.amazon.com/Apple-AirPod
         Used: 14 pages, 0 browser visits, 5.8 MB, 125 s, 10 model reads, 1 match decisions.
compare                         155.0s  
         compare:Sony WH-1000XM5
         Cheapest new, not out of stock, matched: **Amazon** at 248.00 USD.
         - Amazon: "Customers appreciate these headphones for their great sound quality and noise cancelling." "Durabil
         - Best Buy: connection failed (HttpError: error sending request for uri (https://www.bestbuy.com/product/sony-
         - RecordingNow: an article page
         - Costco: robots.txt disallows it
         - Sony: an article page with no link to the product
         - Sony: an article page
         - Target: a product page with no price or stock on it
         - Verizon: connection failed (HttpError: error sending request for uri (https://www.verizon.com/products/sony-
         - Sony: a store for another country (ZA)
         Used: 15 pages, 2 browser visits, 6.8 MB, 155 s, 10 model reads, 0 match decisions.
http     content                 24.9s  http:content
         https://www.amazon.com/dp/B0CCZ1L489
http     content                 25.5s  http:content
         https://www.amazon.com/dp/B09XS7JWHH
http     content                 26.9s  http:content
         https://www.amazon.com/dp/B08PZHYWJS
```
