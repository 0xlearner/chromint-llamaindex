# Purchase and procurement decisions: 2026-12-11

> For a 10-person team: Sony WH-1000XM5 or Bose QuietComfort Ultra headphones? Which is the better buy right now, from where, and for how much in total?

Run: `python examples/scenarios/run.py procurement "…"`, US proxy, 599 s, 33 tool calls.

## Answer

I treated “QuietComfort Ultra” as the **Gen 1** model, not the newer 2nd Gen.

| Candidate | Store | Unit price | Condition | Stock | Seller | Source |
|---|---|---:|---|---|---|---|
| **Bose QC Ultra (Gen 1), Sandstone** | Bose | **$249.00** | New | In stock | Bose | [Bose](https://www.bose.com/p/headphones/bose-quietcomfort-ultra-headphones/QCUH-HEADPHONEARN.html) |
| Bose QC Ultra | Woot | $199.99 unconfirmed | New | Out of stock | Woot | [Woot](https://sellout.woot.com/offers/new-bose-quietcomfort-ultra-headphones-1st-generation-2) |
| Bose QC Ultra, Black | Amazon | $269.99 | New | Only 7 left | Seller not returned | [Amazon](https://www.amazon.com/dp/B0CCZ1L489) |
| **Sony WH-1000XM5, Black** | Crutchfield | **$398.00** | New | In stock | Crutchfield | [Crutchfield](https://www.crutchfield.com/S-pMmMteajCOA/p_158100XM5B/Sony-WH-1000XM5-Black.html) |
| Sony WH-1000XM5, Black | Walmart | $298.00 | New | In stock | Video & Audio Center (marketplace) | [Walmart](https://www.walmart.com/ip/Sony-WH-1000XM5-The-Best-Wireless-Noise-Canceling-Headphones-Black/386006068) |
| Sony WH-1000XM5, Black | Amazon | $248.00 | New | In stock | Video & Audio Center | [Amazon](https://www.amazon.com/dp/B09XS7JWHH) |
| Sony WH-1000XM5, Black | Best Buy | $169.99 | Not stated | Unconfirmed | Not stated | [Best Buy](https://www.bestbuy.com/product/sony-wh-1000xm5-wireless-noise-cancelling-over-the-ear-headphones-black/J7XSRH5CXG) |

**Totals before tax**
- **Bose, 10 units: $2,490.00**, free shipping, direct from Bose.
- **Sony, 10 units: $3,980.00**, direct from Crutchfield.

Passed over: Amazon and Walmart Sony offers are marketplace sales, not the store itself. Best Buy’s page would not load, so its stock and seller are unverified. Crutchfield showed “offers from $328,” but seller and condition were unconfirmed; its confirmed new/direct price is $398. Amazon’s Bose listing has only 7 units, so a 10-unit order would need splitting.

**Risk**
Sony: 4.2★ from 20,513 ratings, 11% 1-star; durability is **737 mentions, 570 negative**, with hinge durability **352 negative of 517**. Buyers report: “the hinge broke… less than 8 months” and “the hinge defect… WILL fail in 12 months or sooner.”

Bose: 4.2★ from 10,323 ratings, also 11% 1-star; reliability **227 negative of 370**, value **256 negative of 393**, and connectivity **256 negative of 407**. Quotes include ear cups “started to fall apart” and “buggy, poorly-made… physically and in the firmware.” Both carry material long-term risk; Sony’s hinge evidence is worse.

What Hi-Fi found Bose better on ANC/comfort and folding, while Sony had longer battery life and better call quality.

**Recommendation:** Buy the **Bose QuietComfort Ultra Gen 1 in Sandstone from Bose: 10 units, $2,490 before tax**. It is $1,490 cheaper, in stock direct from the brand, and avoids Sony’s hinge record. Consider BoseCare for a travelling team. **Runner-up:** Sony WH-1000XM5 from Crutchfield at **$3,980**.

## Tool calls

1. `compare_product({"product": "Sony WH-1000XM5"})`
2. `compare_product({"product": "Bose QuietComfort Ultra Headphones"})`
3. `web_search({"query": "Amazon Sony WH-1000XM5 ASIN"})`
4. `web_search({"query": "Amazon Bose QuietComfort Ultra Headphones ASIN"})`
5. `web_search({"query": "Bose QuietComfort Ultra Headphones buy new in stock"})`
6. `web_search({"query": "Sony WH-1000XM5 vs Bose QuietComfort Ultra review"})`
7. `amazon_product({"url_or_asin": "B09XS7JWHH"})`
8. `amazon_product({"url_or_asin": "B0CCZ1L489"})`
9. `read_url({"url": "https://www.whathifi.com/advice/bose-quietcomfort-ultra-headphones-vs-sony-wh-1000xm5"})`
10. `read_url({"url": "https://www.bose.com/p/headphones/bose-quietcomfort-ultra-headphones-2nd-gen/QCUH2-HEADPHONEARN.html"})`
11. `amazon_product({"url_or_asin": "B0BXYCS74H"})`
12. `web_search({"query": "Sony WH-1000XM5 new in stock Best Buy price"})`
13. `web_search({"query": "Sony WH-1000XM5 B&H Photo price in stock"})`
14. `read_url({"url": "https://www.target.com/p/bose-quietcomfort-ultra-bluetooth-wireless-noise-cancelling-headphones-black/-/A-88914398"})`
15. `compare_product({"product": "B0CCZ1L489", "color": "Black"})`
16. `compare_product({"product": "B09XS7JWHH", "color": "Black"})`
17. `read_url({"url": "https://www.bestbuy.com/product/sony-wh-1000xm5-wireless-noise-cancelling-over-the-ear-headphones-black/J7XSRH5CXG"})`
18. `read_url({"url": "https://www.bhphotovideo.com/c/product/1706293-REG/sony_6505727_sony_wh_1000xm5_wireless_noise_canceling.html"})`
19. `read_url({"url": "https://www.walmart.com/ip/Sony-WH-1000XM5-The-Best-Wireless-Noise-Canceling-Headphones-Black/386006068"})`
20. `read_url({"url": "https://www.bestbuy.com/site/searchpage.jsp?st=Sony+WH-1000XM5+headphones"})`
21. `read_url({"url": "https://www.target.com/p/sony-wh-1000xm5-bluetooth-wireless-noise-canceling-headphones/-/A-86777236"})`
22. `web_search({"query": "Sony WH-1000XM5 Crutchfield price in stock"})`
23. `read_url({"url": "https://www.crutchfield.com/S-NB4QhrFsGOd/p_158100XM5B/Sony-WH-1000XM5-Black.html"})`
24. `web_search({"query": "Bose QuietComfort Ultra Headphones Gen 1 Best Buy price in stock"})`
25. `web_search({"query": "Bose QuietComfort Ultra Headphones Gen 1 B&H price in stock"})`
26. `read_url({"url": "https://www.bose.com/p/headphones/bose-quietcomfort-ultra-headphones/QCUH-HEADPHONEARN.html"})`
27. `read_url({"url": "https://www.bestbuy.com/product/bose-quietcomfort-ultra-wireless-noise-cancelling-over-the-ear-headphones-black/J7C5V6T245"})`
28. `read_url({"url": "https://www.costco.com/p/-/bose-quietcomfort-ultra-headphones-gen1/4201038037"})`
29. `compare_product({"product": "https://www.bose.com/p/headphones/bose-quietcomfort-ultra-headphones/QCUH-HEADPHONEARN.html", "color": "Sandstone"})`
30. `web_search({"query": "Target Sony WH-1000XM5 price $"})`
31. `read_url({"url": "https://crutchfield.com/S-pMmMteajCOA/p_158100XM5B/Sony-WH-1000XM5-Black.html"})`
32. `web_search({"query": "Bose QuietComfort Ultra Headphones B&H in stock $249"})`
33. `compare_product({"product": "https://crutchfield.com/S-pMmMteajCOA/p_158100XM5B/Sony-WH-1000XM5-Black.html", "color": "Black"})`

## How each page was fetched

```
compare                          69.2s  
         compare:Sony WH-1000XM5
         Cheapest new, not out of stock, matched: **Walmart** at 298.00 USD.
         - Amazon: an other page with no link to the product
         - Best Buy: connection failed (HttpError: error sending request for uri (https://www.bestbuy.com/product/sony-
         - Sony: an article page
         - RecordingNow: an article page
         - Costco: robots.txt disallows it
         - Sony: an other page with no link to the product
         - Target: a product page with no price or stock on it
         - Sony: a store for another country (ZA)
         Used: 15 pages, 1 browser visits, 7.1 MB, 69 s, 11 model reads, 0 match decisions.
compare                         115.6s  
         compare:Bose QuietComfort Ultra Headphones
         - Adorama: couldn't read it (access_denied; http:access_denied → browser:error)
         - Best Buy: connection failed (HttpError: error sending request for uri (https://www.bestbuy.com/product/bose-
         - MIS RYOUM: an article page with no link to the product
         - Gear Patrol: an article page with no link to the product
         - Target: a product page with no price or stock on it
         - Brave search 'Bose QuietComfort Ultra Headphones': request failed: error sending request for uri (https://se
         Used: 11 pages, 1 browser visits, 7.2 MB, 116 s, 6 model reads, 2 match decisions.
http     content                  7.1s  brave:__data.json
         https://search.brave.com/search?q=Amazon+Bose+QuietComfort+Ultra+Headphones+ASIN
http     content                  7.5s  brave:__data.json
         https://search.brave.com/search?q=Amazon+Sony+WH-1000XM5+ASIN
http     content                  3.5s  brave:__data.json
         https://search.brave.com/search?q=Sony+WH-1000XM5+vs+Bose+QuietComfort+Ultra+review
http     content                  4.7s  brave:__data.json
         https://search.brave.com/search?q=Bose+QuietComfort+Ultra+Headphones+buy+new+in+stock
http     content                  6.0s  http:content
         https://www.whathifi.com/advice/bose-quietcomfort-ultra-headphones-vs-sony-wh-1000xm5
http     content                  8.1s  http:content
         https://www.bose.com/p/headphones/bose-quietcomfort-ultra-headphones-2nd-gen/QCUH2-HEADPHO
http     content                  8.5s  http:content
         https://www.amazon.com/dp/B09XS7JWHH
http     content                  9.6s  http:content
         https://www.amazon.com/dp/B0CCZ1L489
http     content                  4.2s  brave:__data.json
         https://search.brave.com/search?q=Sony+WH-1000XM5+new+in+stock+Best+Buy+price
http     content                  4.0s  brave:__data.json
         https://search.brave.com/search?q=Sony+WH-1000XM5+B%26H+Photo+price+in+stock
http     content                  5.2s  http:content
         https://www.amazon.com/dp/B0BXYCS74H
replay   content                  7.2s  replay:content(1.00)
         https://www.target.com/p/bose-quietcomfort-ultra-bluetooth-wireless-noise-cancelling-headp
blocked  error                   33.3s  http:error → browser:error
         https://www.bestbuy.com/product/sony-wh-1000xm5-wireless-noise-cancelling-over-the-ear-hea
browser  content                 55.3s  http:access_denied → browser:captcha_or_challenge → browser:content
         https://www.bhphotovideo.com/c/product/1706293-REG/sony_6505727_sony_wh_1000xm5_wireless_n
compare                          61.2s  
         compare:B0CCZ1L489
         Cheapest new black, not out of stock, matched: **TrackPin** at 269.99 USD.
         - Woot: 5★ 70% · 4★ 8% · 3★ 6% · 2★ 5% · 1★ 11% "The Bose QC Ultra are probably the best among this group when
         - Amazon: an other page with no link to the product
         - Device Report: couldn't read it (access_denied; http:access_denied → browser:error)
         - Amazon: robots.txt disallows it
         - Fakespot: an article page with no link to the product
         - Amazon Belgium: robots.txt disallows it
         - Waregrove: couldn't read it (js_shell; http:js_shell(0.01) → browser:error)
         - Amazon: a store for another country (DE)
         - Amazon France: a store for another country (FR)
         - Amazon UK: a store for another country (GB)
         Used: 8 pages, 0 browser visits, 0.9 MB, 61 s, 4 model reads, 2 match decisions.
compare                          74.1s  
         compare:B09XS7JWHH
         Cheapest new black, not out of stock, matched: **Amazon** at 248.00 USD.
         - Amazon: 5★ 69% · 4★ 10% · 3★ 6% · 2★ 4% · 1★ 11% "Great sound but cheap material. It breaks from normal wear
         - ListenUp: color Silver, wanted black
         - RecordingNow: an article page with no link to the product
         - Dell: a listing page with no link to the product
         - Best Buy: connection failed (HttpError: error sending request for uri (https://www.bestbuy.com/product/sony-
         - Deal Tikka: an article page with no link to the product
         - Sweetwater: couldn't read it (access_denied; http:access_denied → browser:error)
         - Sony Community: connection failed (HttpError: error sending request for uri (https://us.community.sony.com/s
         Used: 14 pages, 0 browser visits, 10.8 MB, 74 s, 9 model reads, 0 match decisions.
http     content                  2.1s  http:content
         https://www.walmart.com/ip/Sony-WH-1000XM5-The-Best-Wireless-Noise-Canceling-Headphones-Bl
http     content                  4.7s  http:content(0.83)
         https://www.bestbuy.com/site/searchpage.jsp?st=Sony+WH-1000XM5+headphones
replay   content                  6.4s  replay:content(0.99)
         https://www.target.com/p/sony-wh-1000xm5-bluetooth-wireless-noise-canceling-headphones/-/A
http     content                  7.1s  brave:__data.json
         https://search.brave.com/search?q=Sony+WH-1000XM5+Crutchfield+price+in+stock
blocked  access_denied            2.8s  http:access_denied → browser:error
         https://www.crutchfield.com/S-NB4QhrFsGOd/p_158100XM5B/Sony-WH-1000XM5-Black.html
http     content                  2.9s  brave:__data.json
         https://search.brave.com/search?q=Bose+QuietComfort+Ultra+Headphones+Gen+1+Best+Buy+price+
http     content                  3.0s  brave:__data.json
         https://search.brave.com/search?q=Bose+QuietComfort+Ultra+Headphones+Gen+1+B%26H+price+in+
blocked  error                    1.2s  http:error → browser:error
         https://www.bestbuy.com/product/bose-quietcomfort-ultra-wireless-noise-cancelling-over-the
blocked  access_denied            2.6s  http:access_denied → browser:error
         https://www.costco.com/p/-/bose-quietcomfort-ultra-headphones-gen1/4201038037
http     content                  4.5s  http:content
         https://www.bose.com/p/headphones/bose-quietcomfort-ultra-headphones/QCUH-HEADPHONEARN.htm
http     content                  3.3s  brave:__data.json
         https://search.brave.com/search?q=Target+Sony+WH-1000XM5+price+%24
http     content                  3.1s  brave:__data.json
         https://search.brave.com/search?q=Bose+QuietComfort+Ultra+Headphones+B%26H+in+stock+%24249
browser  content                 38.8s  http:access_denied → browser:content
         https://crutchfield.com/S-pMmMteajCOA/p_158100XM5B/Sony-WH-1000XM5-Black.html
compare                         118.3s  
         compare:https://www.bose.com/p/headphones/bose-quietcomfort-ultra-headphones/QCUH-HEADPHON
         Cheapest new sandstone, not out of stock, matched: **Bose** at 249.00 USD.
         - Verizon: color Black, wanted sandstone
         - Best Buy: connection failed (HttpError: error sending request for uri (https://www.bestbuy.com/product/bose-
         - Amazon: an other page with no link to the product
         - Target: robots.txt disallows it
         - Adorama: couldn't read it (access_denied; http:access_denied → browser:error)
         - Bose: an other page with no link to the product
         - MIS RYOUM: an article page with no link to the product
         - Gear Patrol: an article page with no link to the product
         - Costco: connection failed (TimeoutError: error sending request for uri (https://www.costco.com/p/-/bose-quie
         Used: 12 pages, 1 browser visits, 3.3 MB, 118 s, 7 model reads, 2 match decisions.
compare                         180.0s  
         compare:https://crutchfield.com/S-pMmMteajCOA/p_158100XM5B/Sony-WH-1000XM5-Black.html
         Cheapest new black, not out of stock, matched: **Crutchfield** at 398.00 USD.
         - Sony: not visited
         - Best Buy: not visited
         - Crutchfield: not visited
         - Target: not visited
         - Sweetwater: not visited
         - Sony: not visited
         - Micro Center: not visited
         - Verizon: not visited
         - Audio Advice: not visited
         - Macy's: not visited
         - Walmart: not visited
         - B&H Photo Video: not visited
         - Audio46: not visited
         - Sony: not visited
         - ListenUp: not visited
         Used: 6 pages, 3 browser visits, 3.3 MB, 180 s, 2 model reads, 0 match decisions.
         Stopped early: time budget (180 s) used up.
```
