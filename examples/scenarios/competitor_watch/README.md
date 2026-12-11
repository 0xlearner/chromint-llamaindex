# Competitor price and sentiment watch

For a brand or a seller: a dated snapshot of where your product stands
against competitors on price and on what customers say, in a table you
can diff week to week. Run it on a schedule and compare the rows.

```
python examples/scenarios/run.py competitor_watch     # Sony WH-1000XM5 vs Bose QC Ultra and AirPods Max
python examples/scenarios/run.py competitor_watch 2   # Logitech MX Master 3S vs Razer Pro Click V2
```

Other questions that fit: "We're Anker; snapshot the 737 Power Bank
against the Ugreen Nexode 25000 and the Baseus Blade", "We sell the
Ninja AF101 air fryer; how does it stand against the Cosori Pro LE?"

## What the agent does

1. `amazon_product` for each product, yours first: price, rating, count,
   star split, and every aspect with positive and negative mentions.
2. `compare_product` for each: the price at each store, the lowest and
   highest matched new price, and who sells it.

The answer: a snapshot table (date, lowest matched new price and store,
Amazon price, store spread, rating and count, 1-star share, best and
worst aspect as "% positive of N mentions"), the price position (who is
cheapest where, marketplace sellers undercutting the main offer), the
sentiment position (aspects where you lead or trail, with counts and
quotes), and three things to watch next week, each tied to a number.

## Run: Sony WH-1000XM5 vs Bose QuietComfort Ultra and Apple AirPods Max (2026-12-11)

[Full transcript](runs/2026-12-11-we-sell-the-sony-wh-1000xm5-take-a.md),
199 s, 9 tool calls, through a US proxy.

| Product | Lowest new | Amazon | Rating | 1★ | Best aspect | Worst aspect |
|---|---|---|---|---|---|---|
| Sony WH-1000XM5 | $248.00 (Amazon) | $248.00 | 4.2★ (20,513) | 11% | Noise cancelling 72% of 1,291 | Durability 22% of 737 |
| Bose QC Ultra | $269.99 (Amazon) | $269.99 | 4.2★ (10,323) | 11% | Noise cancelling 83% of 576 | Value 34% of 393 |
| Apple AirPods Max | $429.00 (Walmart) | used only, $351.75 | 4.5★ (8,259) | 6% | Noise cancelling 87% of 314 | Value 44% of 431 |

- **Price:** Sony is the cheapest of the three on Amazon, but Walmart
  prices it at $298, above Bose's Amazon price. Marketplace offers on all
  three undercut the main one (Sony "from $199.99 incl. used").
- **Sentiment:** Sony trails both on noise cancelling, sound and comfort,
  leads Bose on value, and its durability (22% positive, the hinge) is
  the real gap, with quotes.
- **To watch:** the durability share, the $48 gap to the marketplace
  floor, and Bose's thin $22 price gap.

**What went wrong first:** the agent called `amazon_product` with the
three product names. The tool took them as URLs and they failed
(`http:error → browser:error`); the agent then took the ASINs from the
comparisons. The tool now answers a name with what it needs (an ASIN or
an Amazon URL) instead of fetching it.

How the pages came in: three comparisons (11 to 15 pages, 0 to 2 browser
visits each, 46 to 155 s), three Amazon listings over HTTP. Bose.com was
an empty app shell over HTTP and the browser visit failed; Adorama refused; Best Buy reset
the connection. The comparison also proposed a recipe for Verizon from
the pages its model read, for review (`recipes review www.verizon.com`).

## Run: Logitech MX Master 3S vs Razer Pro Click V2 (2026-12-11)

[Full transcript](runs/2026-12-11-we-re-logitech-how-does-the-mx-master.md),
235 s, 10 tool calls, through a US proxy.

- **Price:** the 3S at $89.99 (Logitech, Walmart) against the Pro Click V2
  at $99.99 (Razer); Amazon's 3S listing was out of stock with no price.
- **Sentiment:** the 3S leads on comfort (87% of 300) and quality, and
  trails itself on reliability (49% of 587) and value (45% of 462).
  Amazon gave no aspect data for the Razer, and the answer says so
  instead of comparing aspects it doesn't have.
- **Kept apart:** the Pro Click V2 Vertical, a different model the
  searches surfaced, is a separate row in italics, not mixed into the V2.
- **To watch:** Amazon restocking the 3S, a $68.45 marketplace floor
  under the Vertical's $89.99, and the 3S's reliability share.
