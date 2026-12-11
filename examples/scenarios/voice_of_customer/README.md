# Voice-of-customer research

For a product team: what customers value and what frustrates them, with
mention counts and their own words, turned into requirements. Point it
at your product, a competitor's, or a category.

```
python examples/scenarios/run.py voice_of_customer     # Instant Pot Duo 7-in-1
python examples/scenarios/run.py voice_of_customer 2   # AirPods Pro 2 vs Galaxy Buds2 Pro
```

Other questions that fit: "What do owners of robot vacuums under $300
complain about after six months?", "Why do people return the Kindle
Paperwhite?"

## What the agent does

1. `amazon_product` for each product: rating, star split, Amazon's
   "Customers say" summary, and every aspect with positive and negative
   counts and quotes.
2. One or two sources beyond Amazon: `web_search "<product> problems"`
   or "long term review", then `read_url` on an article or forum thread,
   for problems that show up after months of use.
3. For a category, `web_search "best <category>"` first, then the two or
   three models most named.

The answer: pain points ranked by negative mentions (count, share, a
quote, how widespread), what customers value most, weaknesses shared
across products and differences between them, and three to five product
implications, each tied to the evidence. Prices only if customers bring
them up.

## Run: Instant Pot Duo 7-in-1, for a competing multicooker (2026-12-11)

[Full transcript](runs/2026-12-11-what-do-customers-love-and-hate-about-the.md),
92 s, 7 tool calls, through a US proxy.

- **Amazon:** 4.7★ from 187,075 ratings, 84% 5-star and 3% 1-star. Pain
  points by negative mentions: cooking results (1,103), functionality
  (997), ease of use (814), value (654), cooking speed (604, the 10 to
  15 minutes to pressurize that recipes leave out).
- **Beyond Amazon, a different picture:** an owner-report site puts
  reliability and durability at 39% of reports (23% across pressure
  cookers), with error codes and failures at 13 to 24 months; cleaning
  at 17% (3%), the sealing ring holding odours. A 5-year review adds the
  learning curve on sealing and venting. Amazon's aspect data barely
  shows durability, which is why the prompt asks for a second source.
- **Implications it drew:** a repairable electronics module with a stated
  warranty, a dishwasher-safe lid and an odour-resistant seal, a visible
  pre-heat countdown, a real slow-cook mode, a quieter directional vent.

How the pages came in: two Brave searches, Amazon's listing, two review
pages over HTTP, all in seconds. A HubPages article answered with a bot
check even in the browser (66 s), and the answer doesn't use it.

One wording to read with care: one of Amazon's aspect names for this
product is "cutting performance", which the agent reports as cooking
results; the counts are Amazon's.

## Run: AirPods Pro 2 vs Galaxy Buds2 Pro, for a new pair of earbuds (2026-12-11)

[Full transcript](runs/2026-12-11-we-re-building-wireless-earbuds-what-do-buyers.md),
195 s, 19 tool calls, through a US proxy.

- **Shared pain points:** fit (AirPods 503 negative, 41% of 1,223 fit
  mentions: "I stand up, they fall out"), battery and charging (47%
  negative; "six months later the left earbud won't charge"), and value.
  The Buds2 Pro has far fewer mentions (1,700 ratings against 47,362), and
  the answer says its higher negative shares rest on a small sample.
- **Beyond Amazon:** a two-year AirPods review (noise cancelling fading
  as tips wear, cracks) and What Hi-Fi on the Buds2 Pro (5 h battery with
  noise cancelling, touch controls set off by brushing them).
- **Implications:** an in-app fit test and a fourth tip size, a "tips
  worn" prompt, per-bud charging health, 6 h or more with noise
  cancelling, adjustable touch sensitivity.

It took 19 calls: the agent first passed names to `amazon_product` (the
tool now answers that with what it needs, and the agent found the ASINs),
then ran nine reworded searches for long-term reviews; five of them
timed out after 30 s at Brave through the proxy, and Reddit and RTINGS
gave nothing readable. The
economy rule now in every prompt (about 12 calls, no reworded repeats)
came from runs like this one.
