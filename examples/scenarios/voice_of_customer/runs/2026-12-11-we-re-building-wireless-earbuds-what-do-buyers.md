# Voice-of-customer research: 2026-12-11

> We're building wireless earbuds. What do buyers of the Apple AirPods Pro 2 and the Samsung Galaxy Buds2 Pro complain about most, and what do they value?

Run: `python examples/scenarios/run.py voice_of_customer "…"`, US proxy, 195 s, 19 tool calls.

## Answer

## Sources used
Amazon review data: AirPods Pro 2 USB‑C (B0D1XD1ZV3, 4.6★, 47,362 ratings; 5★84/4★8/3★3/2★1/1★4) and Galaxy Buds2 Pro White (B0B8TDQZ5K, 4.4★, 1,700 ratings; 5★73/1★6; out of stock). A second Buds2 listing (Graphite, B0B8J28VMV) shows 4.3★ from 2,393 ratings with 9% 1‑star but almost no aspect data. **Prices: not shown on either Amazon page.** Long‑term: ScottTalksTech two‑year AirPods review, What Hi‑Fi Buds2 Pro review. Reddit threads and RTINGS were blocked/empty; four Brave searches timed out.

## Pain points, ranked by negative mentions
1. **Sound quality** — AirPods 679 negative (14% of 4,986 mentions). Complaints are the minority, but the biggest raw volume.
2. **Fit / stability** — AirPods 503 negative (41% of 1,223); Buds2 37 negative (49% of 76). *"They fall out. Tried every one of the little cushion things. I stand up, they fall out, both sides."* Both products.
3. **Battery & charging** — AirPods 476 negative (47% of 1,022); Buds2 26 (54% of 49). *"Six months later the left earbud won't charge."* Buds2: *"the right earbud would not hold a charge… kept dying after 1 hour."*
4. **Value** — AirPods 419 negative (30% of 1,420); Buds2 25 (45%). *"for the cost, I expected more polish and fewer compromises."*
5. **Connectivity** — AirPods 309 negative under "game changing" (37% of 856); Buds2 18 (50% of 36). Buds2: *"It doesn't connect to anything except phone."*
6. **Reliability (Buds2 only)** — 29 negative (46% of 64); *"quit after only about 6 weeks."*

Long‑term: two‑year AirPods owner reports ANC "barely works" now, loosening fit, hairline cracks, wax staining; What Hi‑Fi flags Buds2's 5h ANC battery (vs AirPods 6h), over‑sensitive touch controls (music paused by brushing), and ear fatigue in long sessions.

## What customers value
- AirPods: sound quality 86% positive (4,307 mentions), ANC 89% (1,515), comfort 73% (609), hearing‑aid feature 73% (1,611), value 70% (1,001).
- Buds2: quality 74% (121), comfort 74% (112), ANC 70% (38).

## Shared weaknesses and differences
Both are praised for ANC and comfort yet fail the same way: buds drop out of ears, one bud stops charging after months, and ANC fades with worn tips. AirPods' weak spot is fit (41% negative); Buds2's is reliability/durability and a smaller, less durable ecosystem (features gated to Samsung phones, 24‑bit only on Galaxy). Buds2 buyers complain more per mention (battery 54%, value 45% negative) on a far smaller sample.

## Product implications
1. **Ship a fit‑verification step in‑app** (like Samsung's Fit Test) plus a fourth tip size — fit is the top negative across both.
2. **Design for tip wear:** include replaceable tips and a "tips worn, ANC reduced" nudge — ANC degradation is tied to tip aging.
3. **Per‑bud charging health readout + case that charges one bud independently** — "one bud won't charge" appears in both.
4. **Cap ANC battery at 6h+ with quick top‑up**, since 5h was called out directly and battery is 47–54% negative.
5. **Fix accidental touch:** cap touch sensitivity or allow per-action disabling — a named Buds2 frustration.

## Tool calls

1. `amazon_product({"url_or_asin": "AirPods Pro 2"})`
2. `amazon_product({"url_or_asin": "Samsung Galaxy Buds2 Pro"})`
3. `web_search({"query": "Apple AirPods Pro 2 amazon"})`
4. `web_search({"query": "Samsung Galaxy Buds2 Pro amazon"})`
5. `amazon_product({"url_or_asin": "B0D1XD1ZV3"})`
6. `amazon_product({"url_or_asin": "B0B2SFVRC2"})`
7. `amazon_product({"url_or_asin": "B0B8TDQZ5K"})`
8. `web_search({"query": "Galaxy Buds2 Pro problems long term review battery"})`
9. `web_search({"query": "AirPods Pro 2 problems long term review after months"})`
10. `web_search({"query": "\"Galaxy Buds2 Pro\" review problems after a year"})`
11. `web_search({"query": "\"AirPods Pro 2\" long term review complaints"})`
12. `amazon_product({"url_or_asin": "B0B8J28VMV"})`
13. `read_url({"url": "https://www.reddit.com/r/galaxybuds/comments/175mhkp/buds_2_pro_do_not_buy/"})`
14. `web_search({"query": "AirPods Pro 2 problems"})`
15. `web_search({"query": "Galaxy Buds2 Pro review"})`
16. `web_search({"query": "AirPods Pro 2 problems long term review"})`
17. `read_url({"url": "https://www.rtings.com/headphones/reviews/samsung/galaxy-buds2-pro-true-wireless"})`
18. `read_url({"url": "https://scotttalkstech.com/pros-and-cons/airpods-pro-2/"})`
19. `read_url({"url": "https://www.whathifi.com/reviews/samsung-galaxy-buds-2-pro"})`

## How each page was fetched

```
http     content                  8.3s  brave:__data.json
         https://search.brave.com/search?q=Apple+AirPods+Pro+2+amazon
http     content                  7.8s  brave:__data.json
         https://search.brave.com/search?q=Samsung+Galaxy+Buds2+Pro+amazon
http     content                  4.6s  http:content
         https://www.amazon.com/dp/B0B2SFVRC2
http     content                  5.2s  http:content
         https://www.amazon.com/dp/B0D1XD1ZV3
http     content                  2.9s  http:content
         https://www.amazon.com/dp/B0B8TDQZ5K
blocked  access_denied           30.0s  brave:request failed: error sending request for uri (https://search.brave.com/search/__data.json?q=Galaxy+Buds2+Pro+problems+long+term+review+battery&source=web&x-sveltekit-invalidated=01): operation timed out
         https://search.brave.com/search?q=Galaxy+Buds2+Pro+problems+long+term+review+battery
blocked  access_denied           30.0s  brave:request failed: error sending request for uri (https://search.brave.com/search/__data.json?q=AirPods+Pro+2+problems+long+term+review+after+months&source=web&x-sveltekit-invalidated=01): operation timed out
         https://search.brave.com/search?q=AirPods+Pro+2+problems+long+term+review+after+months
http     content                  2.8s  http:content
         https://www.amazon.com/dp/B0B8J28VMV
blocked  access_denied           30.0s  brave:request failed: error sending request for uri (https://search.brave.com/search/__data.json?q=%22Galaxy+Buds2+Pro%22+review+problems+after+a+year&source=web&x-sveltekit-invalidated=01): operation timed out
         https://search.brave.com/search?q=%22Galaxy+Buds2+Pro%22+review+problems+after+a+year
blocked  access_denied           30.0s  brave:request failed: error sending request for uri (https://search.brave.com/search/__data.json?q=%22AirPods+Pro+2%22+long+term+review+complaints&source=web&x-sveltekit-invalidated=01): operation timed out
         https://search.brave.com/search?q=%22AirPods+Pro+2%22+long+term+review+complaints
blocked  access_denied           30.0s  brave:request failed: error sending request for uri (https://search.brave.com/search/__data.json?q=AirPods+Pro+2+problems&source=web&x-sveltekit-invalidated=01): operation timed out
         https://search.brave.com/search?q=AirPods+Pro+2+problems
blocked  access_denied           97.1s  http:captcha_or_challenge(0.00) → browser:captcha_or_challenge(0.00) → browser:access_denied(0.00)
         https://www.reddit.com/r/galaxybuds/comments/175mhkp/buds_2_pro_do_not_buy/
http     content                  5.5s  brave:__data.json
         https://search.brave.com/search?q=Galaxy+Buds2+Pro+review
http     content                  3.4s  brave:__data.json
         https://search.brave.com/search?q=AirPods+Pro+2+problems+long+term+review
http     content                  5.0s  http:content
         https://www.rtings.com/headphones/reviews/samsung/galaxy-buds2-pro-true-wireless
http     content                  9.2s  http:content
         https://scotttalkstech.com/pros-and-cons/airpods-pro-2/
http     content                  9.9s  http:content
         https://www.whathifi.com/reviews/samsung-galaxy-buds-2-pro
```
