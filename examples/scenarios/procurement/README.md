# Purchase and procurement decisions

For an office manager, an IT buyer or a team lead buying several units:
which product, where, at what total cost, and whether it will last.

```
python examples/scenarios/run.py procurement      # 25 Logitech MX Master 3S mice
python examples/scenarios/run.py procurement 2    # Sony WH-1000XM5 or Bose QC Ultra, 10 people
```

Other questions that fit: "We need 12 27-inch 4K monitors for a design
team; Dell U2723QE or LG 27UP850?", "Cheapest reliable source for 40
Anker 735 chargers, new only."

## What the agent does

1. `compare_product` for each candidate: price, condition, stock (with
   "N left" where a store shows it), seller and the cheapest offer from
   any seller, per store, matched to the exact product.
2. `amazon_product` for each candidate: rating, star split and the
   aspects that cost a team money later (durability, reliability, value).
3. One expert review when it compares models and the evidence is thin.

The answer: a price table per candidate (new units; used and open-box
apart), the total at the cheapest store that is new, in stock and sold
by the store or the brand (with why any cheaper row was passed over), the
reliability and seller risk, and a recommendation with a runner-up.

## Run: 25 Logitech MX Master 3S mice (2026-12-11)

[Full transcript](runs/2026-12-11-we-need-to-buy-25-logitech-mx-master.md),
221 s, 6 tool calls, through a US proxy.

- **Answer:** 25 × $89.99 = **$2,249.75 at Logitech.com**, new, in
  stock, sold by the brand. Runner-up Walmart at the same price, if it
  confirms Walmart itself as the seller.
- **Passed over, with reasons:** Walmart (seller not shown), Staples ($89.99
  but out of stock), Amazon ($119.99 from a third-party seller, +$750 on
  the order), CDW (the "for Business" edition, an unconfirmed match).
  Amazon's own listings showed "Currently unavailable".
- **Reliability, from Amazon's aspect data:** 297 of 587 reliability
  mentions negative ("will stop working in a year or two"), against
  comfort at 87% positive. Its advice: buy, but keep spares.
- **No stock depth anywhere:** no store showed "N left", so it says to
  confirm 25 units before ordering.

How the pages came in: two comparisons (16 and 14 pages, 2 browser visits
each, about 100 s each; the second one for the Graphite colour), two
Amazon listings over HTTP after a replayed session hit a check, and
Logitech's own page over HTTP. Best Buy reset the connection, eBay
refused even the browser, and Target's robots.txt disallows the path.
Walmart's row came from its recipe, with no model call.

## Run: 10 headphones, Sony WH-1000XM5 or Bose QuietComfort Ultra (2026-12-11)

[Full transcript](runs/2026-12-11-for-a-10-person-team-sony-wh-1000xm5.md),
84 s, 4 tool calls, through a US proxy.

- **Totals for 10:** Sony $2,319.90 at $231.99 (Woot, selling on Amazon)
  or $2,980 from Walmart itself; Bose $2,699.90 at $269.99 (a reseller on
  Amazon, only 7 left, so a split order) or $3,490 at Sweetwater, a
  second-generation listing it marks unconfirmed.
- **Recommendation:** Bose, for Sony's documented hinge failures (352 of
  517 hinge mentions negative: "they WILL fail in 12 months or sooner"),
  with the Sony as the cheaper runner-up if the budget allows replacements.
- **Where the rows came from:** the comparison tables in the transcript
  show Walmart rows read by its recipe and Amazon rows by the Amazon
  parser, so neither needed a model.

**The first try went wrong, and changed the prompt.** Told to price only
offers sold by the store or the brand, the agent passed over Amazon and
Walmart's marketplace sellers and searched store by store for a direct
seller: [33 tool calls in 599 s](runs/2026-12-11-for-a-10-person-team-sony-wh-1000xm5-before-prompt-fix.md),
ending at Crutchfield's $398 and a Sony total $1,500 too high. The prompt
now asks for the cheapest new in-stock total plus the cheapest
store-or-brand total from the rows it already has, and every scenario
works to a budget of about 12 tool calls.
