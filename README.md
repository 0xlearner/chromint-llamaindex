# chromint-llamaindex

A [LlamaIndex](https://www.llamaindex.ai/) reader and agent tools built on
[chromint](https://chromint-28aa80.gitlab.io/). When an agent picks up a URL,
the reader tries chromint's Chrome-exact HTTP client first. A fast "System
One" decision model judges whether the response is the real page. Only when
it isn't, and a browser could help, does the reader mint a session in real
Chrome. It then replays that session over HTTP for the rest of the site.
Every page comes back as a LlamaIndex `Document` that says how it was
fetched.

The demo is a shopping analyst built on DeepSeek. It answers "is this
product good value right now?" from Amazon ratings and review insights,
store prices across retailers, expert reviews and Etsy listings.

```
→ amazon_product({"url_or_asin": "B09XS7JWHH"})
→ web_search({"query": "Sony WH-1000XM5 price"})
→ web_search({"query": "Sony WH-1000XM5 review"})
→ web_search({"query": "Etsy headphone stand wood"})
→ read_url({"url": "https://www.rtings.com/headphones/reviews/sony/wh-1000xm5-wireless"})
→ read_url({"url": "https://www.etsy.com/listing/1433029608/wood-headphone-stand-headphone-holder"})
→ read_url({"url": "https://www.soundguys.com/sony-wh-1000xm5-review-71783/"})

| Store    | Price        | Rating        |
| Costco   | $162.97      | —             |
| Amazon   | $197.99      | 4.2★ (20,496) |
| Sony     | $198.00      | 4.4★ (6,645)  |
| Best Buy | $245.99      | 4.6★ (6,881)  |
| Walmart  | $298.00      | —             |
...
Durability 22% positive (165/731): "hinge broke after less than a year of light to normal usage"
Verdict: good value at $198, half the $400 MSRP. Not at $246–$299. ...
```

(Excerpt from a run of `examples/value_agent.py` through a US proxy, 31 s.)

## Where it's useful

Any LLM workflow that reads the public web runs into the same problem.
Fetchers hit bot walls, sign-in pages, consent screens and empty
JavaScript shells, and pass them on as if they were content. The agent
then reasons over "Just a moment…" or "Sign in", or a RAG index quietly
fills up with them. Browser-only scrapers avoid the walls but are slow and
expensive on every page. chromint-llamaindex fetches over HTTP when it can,
knows when it got the real page, uses a browser only when one would help,
and tells you which it did.

Four of these come as runnable agents in
[examples/scenarios/](examples/scenarios/README.md): procurement,
competitor watch, voice of the customer and marketplace research, each
with a README and transcripts of real runs.

**Purchase and procurement decisions.** "Is this worth buying, and where?"
for consumers, or "which of these three models should we standardize on?"
for an IT or office-supplies buyer. The agent combines store prices across
retailers (from Brave's product data, including stores it never visits)
with Amazon's rating histogram, what customers praise or complain about,
and expert reviews. It cites every number. This is the demo.

**Competitor price and sentiment watch for sellers and brands.** Put your
product and your competitors' through `amazon_product` and `web_search` on
a schedule. You get price, rating, the share of 1-star reviews, and how
customers rate each aspect (durability 22% positive, value for money 42%)
as flat metadata that's easy to diff from week to week. A brand sees when
a competitor drops its price, or when its own "battery life" sentiment
slips after a firmware update.

**Voice-of-customer research for product teams.** Amazon's aspect insights
put a number and real quotes on what customers think: "566 of 731
durability mentions are negative; the hinge breaks within a year". Read
across a category, they show the weaknesses competitors share and the
features buyers care about. That's input for a roadmap or a spec sheet,
without scraping a single sign-in-gated review page.

**Clean RAG ingestion from the live web.** Use `ChromintWebReader` as the
loader for a research assistant or knowledge base that indexes public
pages: docs, articles, listings, regulators' and competitors' sites. The
judge keeps captcha pages, access-denied pages, sign-in walls and 404s out
of the index. They come back marked `blocked` with the reason, so you can
filter them (`include_blocked=False`) instead of embedding them. Every
Document records how it was fetched, which helps when an answer needs a
source you can trust.

**A quality gate for an existing crawler.** The judge works on its own:
give it a status, URL, HTML and text, and it returns a page kind with a
probability. Put it after any fetcher to route pages: index the content,
retry the walled ones with a browser, drop the 404s, and send sign-in
pages for review. The rules make most calls in microseconds; the model
takes only the unclear ones.

**Marketplace and listing research.** Sourcing handmade suppliers on Etsy,
comparing listings, or keeping an eye on a housing market (Zillow search
pages read over plain HTTP). Pages that refuse a plain client, like Etsy
search, are minted once in Chrome and then replayed over HTTP in seconds
for the rest of the session.

**Deal and price-drop alerts.** Run the value agent daily on a wishlist. It
reads current store prices and price-history pages (camelcamelcamel, behind
Cloudflare, passes in Chrome by itself), and flags when a product falls
below the price where its reviews say it's worth buying.

**Research and fact-checking.** Analysts and journalists can point an agent
at a list of public sources and get each one back as text, or a plain
statement that it couldn't be read and why, rather than a hallucinated
summary of a bot-check page.

What it isn't for: anything behind a login, private data, or high-volume
crawling. It reads public pages at a polite pace (a couple of requests per
site at once, spaced with jitter), and it reports refusals instead of solving them. Check a site's terms before you
automate against it.

## How it works

```
        LlamaIndex FunctionAgent (System Two: DeepSeek)
        tools: web_search · read_url · amazon_product
                              │
                ChromintWebReader.aload_data(urls)
                              │
  search.brave.com? ──► Brave's data API over HTTP (no browser, ever)
                              │
  ┌───────────────────────────▼─────────────────────────────────────────┐
  │ FetchLadder, per URL, each rung at most once                        │
  │  saved session for the host? ─► REPLAY ── ok ─────────────► done    │
  │                                 walled: drop the session            │
  │  HTTP (chromint Client) ───────────────── ok ─────────────► done    │
  │  in the way, and a browser could help:                              │
  │  BROWSER (Minter, real Chrome) ─► wait out passive checks ─► done   │
  │                                    (session saved for the host)     │
  │  a sign-in page or a 404: stop; a browser won't fix it              │
  └───────────────────────────┬─────────────────────────────────────────┘
          Judge after every rung: rules → System One decision model
                              │
          site parser (Amazon) or markdown + JSON-LD
                              ▼
  Document(text, metadata={fetched_via, page_kind, product_*, ...})
```

- **Judge (`judge.py`).** Cheap rules settle the clear cases: 403/429, known
  challenge pages, a password field on a short page, a long page of real
  text that stayed where it was asked for (flagged `partial` when its HTML
  looks only partly rendered). Link-heavy pages and redirects to
  another section, a parent path or the homepage go to the model, which is
  shown both the requested and the final URL. A System One model
  ([pplx-decider-v1.3](https://huggingface.co/perplexity-ai/pplx-decider-v1.3)
  on [codiv.ai](https://codiv.ai/)) answers the rest. It reads a compact
  summary of the response once and returns calibrated probabilities for "is
  this the real content?" and "what kind of page is this?" (content,
  captcha, access denied, login wall, empty JS shell, not found, error). It
  never writes text, so it can't go off-schema. If it's unavailable, the
  rules decide.
- **Ladder (`ladder.py`).** HTTP first. A browser only for kinds a browser
  can fix. One Chrome is shared across requests (a few sites' tabs at
  once), and sessions are saved per host in `.sessions/` and replayed over
  HTTP afterwards.
- **Reader (`reader.py`).** One `Document` per URL. A page nothing got past
  becomes a short Document saying why ("got a sign-in page …"), not an
  exception, so the agent can move on.
- **Site parsers (`sites/`).** See [Amazon](#amazon) and
  [Brave Search](#brave-search) below.

### Rules vs the decision model

`eval/` measures the judge on **469 real responses** fetched over plain HTTP
from 150 hosts. Hosts are a seeded sample from Brave results for 51 everyday
queries, plus 34 hand-picked hard cases. Each host is probed three ways so
the set oversamples where rules break: the page Brave ranked, a made-up path
(404s and "soft 404s" served with status 200), and `/login` (sign-in walls,
redirects, app shells).

Labels come from a third model (DeepSeek V4 Pro) with a written rubric and a
richer view of each page than either judge gets; it doesn't know which probe
made the response. `eval/evaluate.py` writes every case where labeler, rules
and decider disagree on the ladder's action to `review.csv`, and corrections
in `corrections.jsonl` override. Those 46 cases were checked by a person
(2026-12-11): 41 labels stood, 5 changed (two "Redirecting to sign in…"
shells are sign-in walls, a `/login` that shows qz.com's missing-page shell
and a cinema page redirected to the homepage are not found, and Nike's
men's-shoes listing is content).

| Judge | Ladder action right (accept / escalate / stop) | 95% CI |
|---|---|---|
| Rules alone | 440/469 (93.8%) | 91.3–95.7% |
| Decision model alone | 463/469 (98.7%) | 97.2–99.4% |
| `auto` (rules, model when unsure) | 458/469 (97.7%) | 95.8–98.7% |

- **On the same responses, the model is right where the rules are wrong 28
  times, the reverse 5** (exact McNemar p = 7·10⁻⁵). Page-kind accuracy:
  92.8% vs 98.5%.
- **The model hands the agent nothing that isn't the page:** 0 false
  accepts, against 20 for the rules (12 soft 404s, 6 sign-in pages). Its 3
  refusals of content are `/login` probes that redirect to an unrelated
  article (zdnet, javacodegeeks), which arguably are soft 404s, and Nike's
  `/w/mens-shoes` redirected to `/w/`. Its other 3 errors: Best Buy's
  block taken for a missing page (so no browser retry), and two app shells
  (WhatsApp Web redirecting to `/login/`, a made-up path) called a sign-in
  page and a missing page.
- **Calibration:** Brier 0.004, ECE 0.014 for P(content), and its misses sit
  at 0.17–0.47, not at the top of the scale.
- **`auto` asks the model for 16% of responses**, so the other 84% skip a
  call that takes 1.7 s median hosted on codiv.ai (0.1–0.6 s self-hosted on
  a GPU, the project reports). Its 4 false accepts are
  pages the fast accept still takes: three soft 404s served at the URL
  asked for with thousands of characters of real text, and a forum sign-in
  page with 1,500 characters around its password field.
- **The URL doesn't give the answer away.** The made-up-path probes say
  `page-that-does-not-exist`; `evaluate.py --mask-probes` swaps that for a
  plausible slug, and every judge's action accuracy stays the same.
- **Not a held-out result for the rules.** The link-share, text-length and
  redirect rules and the model's question wording (2026-12-14) were set
  looking at this set's errors. The model itself is not trained on it.

**Before that change** (rules fast-accepting any 2,000 characters of
markdown, model shown only the final URL): rules 90.4%, model 98.1%, `auto`
97.2%. The model's 7 errors were all soft 404s accepted as content, four of
them at P(content) = 1.00: it couldn't tell a homepage served for a missing
page from the page, because it never saw which URL was asked for. Asking
"is this content *at the requested URL*" fixed those but made it accept
`/login` pages as content (a sign-in form *is* what `/login` asks for); the
question now names sign-in forms and "an unrelated page served instead of
the one requested" explicitly.

Rebuild it: `eval/build_set.py` → `eval/fetch.py` → `eval/label.py` →
`eval/evaluate.py` (the data lands in `eval/data/`, not committed: it's
third-party HTML).

### Pages that need JavaScript to finish

A response can be real text and still not be the page: the header, a
legend, a course description, while the scores, standings or listings
arrive by JavaScript. `eval/hydration.py` measures this on 826 pages: the
eval's 2xx content and app-shell pages, about 110 pages of sites built as
JavaScript apps, and up to four sibling pages of each (575 in all, same URL template,
taken from the seed's links). Each page is fetched over HTTP and, seconds
later, in the browser. A page is a **shell** when the browser shows the
content and HTTP has less than half of it (compared by five-word runs,
since the two views format text differently and counters tick between
fetches; lines about cookies or consent don't count); **complete** when
HTTP already has at least three quarters. Of 627 usable pages, 133 are
shells. The automatic calls were checked by Claude against both views
(marked `"by": "claude"` in `hydration_corrections.jsonl`); bot checks
that only HTTP got (Amazon, PyPI, Reddit) are left out, and pages whose
HTTP text had the article (forum posts, GeeksforGeeks) count as complete.

Hosts are split in two by a hash; the rules were designed on `dev` only.

**What the judge sees in one response.** No signal in the HTML separates
shells from finished pages: app state JSON is as large on fully
server-rendered pages (Walmart: 1.4 MB), loading placeholders show up on
both. So the signals don't refuse a page, they flag it **`partial`**:
≥ 10 loading placeholders, app state data over 20× the visible text, or
tables shipped inside HTML comments (Sports Reference's standings). The
model reads the start of the text and can't know a table is missing;
telling it about the signals made it worse on dev, so it isn't told.

**What a crawl learns.** The ladder keeps a render memory per URL
template (`rendermemory.py`, after Crawlee's adaptive crawler): when a page
is checked in the browser too, the two texts are compared the same way and
the template is recorded as `needs_browser` or `http_ok` in
`.render-memory/<host>.json`. Later pages of a `needs_browser` template go
straight to the browser; `http_ok` templates are re-checked on a falling
sample (50%, 25%, … down to 5%) so a site that changes is noticed.
`CHROMINT_RENDER_CHECK` picks which new templates are checked:

| Policy, `auto` judge | dev (65 shells, 325 complete) | **test**, held out (68 shells, 169 complete) |
|---|---|---|
| Judge alone (escalates walls and bare shells) | 19/65 shells; 1% of complete pages rendered | 27/68; 1% |
| `off`: … plus pages flagged `partial`, nothing learned | 49/65; 18% | 39/68; 14% |
| `suspect` (default): flagged pages teach their template | 52/65; 19% | **39/68; 14%** |
| `host`: also new templates on new hosts or hosts with JS pages | 60/65; 53% | **66/68; 56%** |
| `new`: every new template | 64/65; 68% | **67/68; 65%** |

(Pages are replayed per site, seed first, with the labels standing in for
the check's comparison: `eval/hydration.py crawl`.)

- **Shells the judge can't see are caught only by checking.** Google
  Finance's earnings tab, CNBC and Quartz quotes, Letterboxd's film pages,
  SoundCloud playlists: enough server-rendered text to look finished and no
  placeholder. Held out, `suspect` misses 29 of 68; `host` misses 2.
- **The cost is per template, not per page.** The set has about five
  pages per site, so most checks above are first visits. Over a template's
  pages, checks fall to 49% of 5 pages, 23% of 20, 11% of 100 and 6% of
  1,000. A long crawl of a site pays about the 5% re-check floor; a list of
  one-off URLs on many sites pays a browser visit for almost every page
  under `host` or `new`.
- **Reading the app's data from the HTML doesn't help.** An extractor for
  `__NEXT_DATA__`, Next's flight data, Nuxt's payload and Apollo state
  turned 1 shell of 133 into complete: on these sites the missing content
  isn't in the HTML at all; it comes from a later request.
- **Where the page came from** is in the Document's metadata:
  `completeness` is `rendered` (the browser's page), `checked` (HTTP,
  compared with the browser), `remembered` (its template's verdict was
  used) or `unchecked`; `partial: True` when the HTML looked unfinished.
  A failed browser visit keeps the HTTP page. A caller that knows what it
  needs does better still: `FetchLadder.render(url, until=pattern)` waits
  for the price or table it's after.
- **One-off URLs: the caller decides.** Memory can't help a URL whose
  template hasn't been seen, and rendering every such page costs a browser
  visit each. So an unchecked page says so instead: `read_url` ends its
  result with a note that parts filled in by JavaScript may be missing
  (stronger when the page looked `partial`), and the agent can call
  `read_url(url, render=True)` when what it needs isn't there. The reader
  takes the same flag (`aload_data(urls, render=True)`): the page is
  rendered too, the fuller view kept, and the comparison remembered for
  its template, so the next page of it is read right without asking.
  Live: Premier League's table page came back as 140 words over HTTP with
  the note; with `render=True`, 562 words with the table, and the next plain
  read went to the browser on its own. Letterboxd's popular films compared
  as complete over HTTP and stayed on HTTP. With a real LLM
  (`examples/read_agent.py`, DeepSeek, empty render memory), asked for
  Apple's price and market cap on CNBC's quote page, the agent got the
  HTTP page with the note, called `read_url(url, render=True)` on its own
  (761 → 943 words, the live quote), and `cnbc.com/quotes/{}` was
  remembered as needing the browser. Where the HTTP page had the data (BBC's
  table) it answered from it without rendering.

**When the browser reads the page.** Waiting for the network to go quiet
isn't enough: 59 of 191 pages never go quiet in 25 s (ads, live data),
and app pages fill in after it. The browser now waits for network quiet
(at most 6 s), scrolls once, and reads when the text hasn't grown for 2 s
(at most 10 s more). Measured within one visit against the text at 25 s
(`eval/waits.py timeline`, 3 tabs):

| Wait | Median after open | Slowest 10% | Pages with ≥ 90% of the text |
|---|---|---|---|
| Network quiet, cap 15 s (before) | 5.2 s | 15.0 s | 172/191 |
| Quiet (cap 6 s), scroll, text still 2 s (now) | 7.6 s | 9.0 s | **182/191** |
| Fixed 15 s | 15.0 s | 15.0 s | 188/191 |

**No cheaper renderer.** `eval/renderers.py` read the same 200 pages with
the ladder's Chrome, the same Chrome with images, web fonts and
autoplaying media switched off, and chrome-headless-shell 159 (Chrome for
Testing, with the windowed Chrome's User-Agent). Blocking saved no time
(16.8 s vs 16.9 s median with 9 tabs busy) and 7% memory, and lost text:
164 of 187 pages had ≥ 90% of Chrome's text. The headless shell used a
third less memory but had 128 of 185, a different TLS fingerprint (JA4:
16 extensions, not 17) and header order, `HeadlessChrome` in its client
hints, no plugins or WebGL, and chromint refused every session it made.

Rebuild it: `eval/hydration.py fetch` → `expand` → `label` → `evaluate` →
`crawl`; `eval/waits.py timeline` → `analyze-timeline`; `eval/renderers.py
identity|content --shell PATH` (the model's answers are cached in
`eval/data/hydration_decider.jsonl`).

### Amazon

Full review pages need a sign-in, but a product page fetched over plain
HTTP carries what a value judgement needs. `sites/amazon.py` turns about
2 MB of HTML into about 5k characters:

```
ASIN B09XS7JWHH | Brand: Sony | Price: $197.99 | Stock: in_stock ("Only 2 left in stock - order soon.") | Condition: used (only used offers in the buy box) | 1K+ bought in past month
4.2 out of 5 from 20,496 ratings
5★ 69% · 4★ 10% · 3★ 6% · 2★ 4% · 1★ 11%

## Customers say (Amazon's AI summary of the reviews)
Customers find these headphones to be the best in their class ... The durability is concerning ...

| Aspect          | Sentiment | Mentions | Positive   | Negative |
| Sound quality   | positive  | 1657     | 1248 (75%) | 409      |
| Value for money | mixed     | 847      | 357 (42%)  | 490      |
| Durability      | negative  | 731      | 165 (22%)  | 566      |
...
### Durability
<summary> > "Garbage, hinge broke from me picking it up less than 8 months after I bought it"
```

The buy-box price only shows when Amazon delivers to the visitor's
location. From outside the US, the Document says "Price: not shown
(delivery location: …)" instead of guessing.

**Stock and condition.** Every source maps to one vocabulary (`stock.py`):
`in_stock`, `out_of_stock`, `preorder`, `backorder`, `unknown`. On Amazon it
comes from the buy box's wording, with the units left when stated
(`product_stock_left`). Some pages leave that box empty; then a working Add
to Cart button means `in_stock`. The Sony page above shows why condition
matters: its "Only 2 left" sits in a *used-only* buy box, so the $197.99 is
for a used unit (`product_condition: used`). JSON-LD pages on other sites
give `product_stock` from their schema.org `availability`.

### Brave Search

`sites/brave.py` is ported from a Rust Brave Search client. Brave's results
page is a SvelteKit app that loads its data from `/search/__data.json`
(devalue-encoded). chromint's HTTP client gets a 200 from it, while curl
gets a 429. That held even while Brave was showing this IP a "Verify" check
on the HTML page. Results include Brave's own **store product data**
(retailer URL, price, offer range, rating), so a price comparison needs no
visit to the stores.

The Document ranks the stores in Brave's order, so you see who comes up
first as well as who's cheapest:

```
| Store rank | Result # | Store     | Price   | Offers          | Stock      | Rating        |
| 1          | 1        | Best Buy  | $245.99 | $245.99–$254.97 | not stated | 4.6★ (6,881)  |
| 2          | 2, 4, 11 | Sony      | $198.00 |                 | not stated | 4.4★ (6,645)  |
| 3          | 8        | Smartprix | $198.00 |                 | not stated | 4.2★ (108)    |
| 4          | 15       | Costco    | $162.97 |                 | not stated |               |
Top store: Best Buy (result #1). Cheapest: Costco at $162.97 (result #15).
```

The top-ranked store was the most expensive, and the cheapest was 15th.
Metadata carries the same as flat fields: `store_ranking`
("Best Buy#1 245.99; Sony#2 198.00; …"), `top_store`, `top_store_position`,
`cheapest_store`, `cheapest_store_price`, `cheapest_store_position`;
`SearchPage.stores()` gives it as objects. Stock shows when Brave's offer
data includes schema.org `availability`. In the results seen so far it
doesn't, so the column usually reads "not stated" and the store page (or
Amazon's parser) has the answer. Cloaked `/go/v1/` links resolve with one 142-byte
302 each. Refusals are reported and never solved.

## Comparing one product across stores

`compare_product` (an agent tool, or `compare.Comparison` in code) answers
"where is this cheapest, and is it the same thing?" from each store's own
product page, not from search snippets:

1. **Pin down the product.** An ASIN or a product URL is read first and
   becomes the reference (brand, identifiers, a short search name). A name
   is used as given.
2. **Find stores.** Brave searches for "<product>" and "<product> price".
   That gives one candidate per site, in Brave's order. Review sites,
   forums and price trackers are left out.
3. **Read each store**, at most 3 pages each. The first is the result page.
   If that's a search page, a category or the wrong variant, the crawler
   follows the link on it that names the model. It never follows sign-in,
   cart or account links, and it obeys robots.txt.
4. **Match.** `exact` means the same GTIN or MPN. `likely` means the same
   brand and model number, or the name when there's no model number.
   `different` (another model or brand) is dropped. `unsure` is kept and
   flagged, e.g. when the name adds an edition word like "Ultra", "Pro" or
   "2nd Gen" that the product didn't have.
5. **Extract** into one product record (`product.py`): name, brand,
   identifiers, price, list price, condition, stock (and units left),
   seller, shipping, rating and count, features, specs and review lines.
   Which source wins, per field:

   Amazon's parser > a reviewed site recipe > a model reading the page
   text > JSON-LD, microdata, OpenGraph

   The model is asked unless Amazon's parser or a recipe already gave the
   name, price, stock and rating. Its answers are **grounded**: a value is
   kept only if the page prints it (prices and counts in any usual format,
   names by most of their words, quotes verbatim). Declared data fills
   what's left, and the [eval](#extraction-and-matching-eval) is why it
   ranks last. Each field records which source supplied it.

**Variants: colour, size, capacity.** Each offer records the variant its
page is for. That comes from Amazon's variant selector, JSON-LD, the
grounded model, or the product name ("…, 6 Quart, Black").
- **Asking for a variant.** Name it in the search ("Instant Pot Duo
  7-in-1 6 quart", "Sony WH-1000XM5 silver") or pass `color`, `size` or
  `capacity`. Units are normalised: 6-Quart = 6 qt, 256GB = 256 gb,
  65" = 65 in.
- **Wrong variant on the page.** If a store's page is the right product
  but the wrong variant, the next page is the link on it that names the
  wanted one.
- **The table** shows each row's variant: ✗ for the wrong one, ? when the
  page doesn't say. Wrong variants are listed but not compared.
- **The cheapest** is among offers confirmed to be the wanted variant.
  Only if none are confirmed does it fall back to one whose page doesn't
  say, flagged as such. With no variant named, it's the cheapest new
  offer of any variant.
- **Capacities aren't model numbers.** "6QT", "128GB", "55-inch" and
  "7-in-1" are no longer taken for model numbers, which had made Instant
  Pot's own "Duo 6QT" page look like a different model.

**Prices filled in by JavaScript.** Sometimes plain HTTP gets a product
page with no price, or no name and price. If the run still has browser
visits left, it then loads the page in the browser:
- **Waiting for the price.** It scrolls once (deferred parts load when
  seen) and waits up to 10 s for a price to appear in the page's text.
- **The rendered page** is read again and kept only if it has a price.
  The row's source says "(rendered)".
- **One browser visit is held back for this.** A walled store escalating
  to the browser rarely gets through, while a readable page that only
  lacks its price usually does.
- **Live, from a residential connection:**
  - Target "Instant Pot 6qt Duo Plus": $99.99.
  - Costco Same-Day "Logitech MX Keyboard and Mouse Combo": $56.72, in
    stock.
  - In a full comparison, Target's row came in at $99.99 from the rendered
    page.
- **Not through the proxy.** Over the US proxy, Target's page renders but
  its price service never answers.
- **"Browse as a guest."** Costco Same-Day sends a new visitor to a landing
  page: "Sign in via Costco.com" or "Browse as a guest".
  - The browser picks guest, the choice a visitor without an account
    makes, and goes back to the product page.
  - A "Browse / Continue / Shop as guest" button is the only thing it
    clicks; sign-ins and captchas stay out of scope.
  - Its saved session then lets later visits skip the landing page.

**Reviews.** Ratings and review lines come with each store's product page:
- **Star breakdowns** ("5★ 73% · 4★ 15% …") are read by the grounded
  model and only kept if the page prints them.
- **A store's reviews page** is followed when the product page lacks a
  breakdown or review lines and the store has page budget left. The link
  has to be this product's reviews: it must share part of the product's
  path, which rules out a store's own `/review/customer/` testimonials.
  It never goes to "write a review" or sign-in pages.
- **In practice** few stores link a reviews page in their HTML. Dyson
  (`/v15/reviews`) and Sony (`…/reviews-ratings`) do. Best Buy and
  Walmart load reviews by JavaScript from an on-page tab. Even Dyson's
  reviews page holds only the breakdown, not the review text.
- Amazon's full reviews need a sign-in, so Amazon is skipped; its parser
  reads the AI summary, the aspects and the breakdown.

**Sellers.** Each row shows the main (buy-box) seller and the lowest offer
from any seller, read from the product page itself:
- **Amazon:** the buy-box seller ("Focus Camera LLC"), and "New & Used
  (41) from $169.00" behind "See All Buying Options".
- **JSON-LD:** an AggregateOffer's `lowPrice` and `offerCount`.
- **Elsewhere:** the grounded model reads a page's "more sellers from $X"
  line.

"Cheapest" stays the main offer, the one the buy button gets you. When
another seller undercuts it, a line says where and from how much, and
whether that includes used units.

A run on the Bose QuietComfort Headphones (ASIN B0CCZ26B5V, US proxy):

```
| Store    | Brave # | Match                       | Price   | Condition | Stock             | Rating        | Seller   | Read from |
| Amazon   | -       | exact (the product you gave)| not on page |       | unknown           | 4.5★ (23,374) |          | amazon    |
| Best Buy | 5       | likely (name matches)       | $189.00 | new       | in_stock          | 4.7★ (4,085)  | Best Buy | json-ld   |
| Walmart  | 14      | likely (name matches)       | $199.99 | open_box  | in_stock (1 left) | 4.5★ (4,947)  |          | llm       |
| Verizon  | 12      | likely (name matches)       | $359.99 |           |                   | 4.5★ (1,400)  |          | llm       |
| Dell     | 5       | unsure (name adds 2nd, gen) | $219.00 |           |                   | 5.0★          | Dell     | json-ld   |
| Costco   | 3       | unsure (name adds 2nd, gen) | $319.99 | new       | in_stock          |               |          | json-ld   |
Cheapest new, not out of stock, matched: Best Buy at 189.00 USD.
Used: 9 pages, 2 browser visits, 10.1 MB, 120 s, 6 model reads.
```

Dell and Costco sell the newer 2nd Gen, and the match says so instead of
comparing it. Walmart's lower price is an open-box unit. Amazon's page
had no featured offer at the time, only "See All Buying Options".

**Budgets.** Defaults: 8 stores, 3 pages each (24 at most), 3 browser
visits, 60 MB and 180 s per run. When a limit is hit, the run returns
what it has, plus a "Not compared" list saying why for each store
(robots.txt, a wall, the budget). On 85 product pages gathered from Brave
results, structured data alone gave a price on 46.

**Where you search from matters.** Brave localizes results to the IP even
with a US country cookie, and Amazon hides its price outside its delivery
area. A run is for one country (`country="us"` by default). Stores for
other countries are skipped by their URL before a visit, or by their
currency after one. For US prices, run with the US proxy
(`CHROMINT_USE_PROXY=1`).

### Extraction and matching eval

`eval/products.py` scores extraction field by field and the matcher, on 85
store pages from Brave results for 9 product searches (75 of them product
pages). Labels come from DeepSeek V4 Pro reading more of each page, with a
verbatim quote required for every value. A value whose quote isn't on the
page is dropped. They're model labels, not human ones: disagreements go to
`eval/data/products_review.csv`, and corrections override them. Each cell
is right / wrong / missing, out of the pages that show the field:

| Field | Declared data alone | Model alone | Pipeline |
|---|---|---|---|
| name | 41 / 8 / 26 of 75 | 74 / 1 / 0 | 70 / 4 / 1 |
| brand | 21 / 0 / 53 of 74 | 74 / 0 / 0 | 72 / 1 / 1 |
| **price** | 37 / 2 / 18 of 57 | 57 / 0 / 0 | **57 / 0 / 0** |
| currency | 38 / 0 / 20 of 58 | 45 / 0 / 13 | 56 / 0 / 2 |
| stock | 22 / 5 / 20 of 47 | 33 / 2 / 12 | 35 / 1 / 11 |
| condition | 11 / 0 / 11 of 22 | 19 / 0 / 3 | 22 / 0 / 0 |
| rating | 3 / 0 / 34 of 37 | 37 / 0 / 0 | 37 / 0 / 0 |
| rating count | 5 / 0 / 39 of 44 | 41 / 1 / 2 | 40 / 1 / 3 |

**Page text now has a space between elements**, after Costco Same-Day
showed what gluing did:
- **Stock.** "Read more" + "Out of stock" read as "Read moreOut of
  stockOut of stock…", so the model's correct "Out of stock" failed
  grounding.
- **Price.** "$56.72" + "1 each" read as "$56.721". The price only passed
  because 56.721 is within a tenth of a cent of 56.72.
- **The one "wrong" rating count is a labeling error from the same cause.**
  Target prints "287" (ratings) beside "85 Questions"; glued, the labeler
  read "28785". The pipeline now reads 287, which is correct.
- **Stock and condition wording must now appear on the page verbatim.**
  Matching most of its words let "In stock" pass on a page that said "Out
  of stock".

Re-extracting with spaced text improved the model's reads of name, brand,
price and ratings.

The Walmart recipe was right on all 14 Walmart pages for name, price,
rating and count.

Matching, against "is this the product that was searched for?":

| Label | likely | unsure | different |
|---|---|---|---|
| same product | 57 | 4 | 0 |
| another model or edition | **0** | 13 | 0 |

The first run of this eval changed the design:
- **Declared data was wrong in specific ways.** Template stock said
  "InStock" on sold-out pages (5 times). The regular price sat beside a
  sale. The brand was the store ("Dyson Pakistan Store", "megagamespk").
  So declared data now ranks below the grounded model, and a declared
  brand must appear in the product's name to be kept.
- **The pipeline asked the model too rarely.** It asked only while name,
  price or stock was missing, so ratings and counts stayed empty. Rating
  is now one of the fields that trigger the model.
- **The matcher let 10 different products through as "likely":** "MX
  Master 3S for Mac", "V15 Detect Absolute", "Duo Mini". The edition check
  only ran on name matches. It now runs on model-number matches too, with
  more edition words and generation numbers ("2nd Gen" vs a search
  without one). Matching "Ultra-fast" or "Refurbished" as editions had
  over-flagged; that's fixed too.
- **Stock wording** like "Stock Info: Available" and "Email me when
  available" is now read.

Model results vary by a page or two between runs, even at temperature 0.
The 5 same-product pages left "unsure" are abbreviations ("QC Ultra" for
"QuietComfort Ultra"), "Mini" sizes the labeler called the same product,
and a page that leaves the brand out of the name.

**Unsure matches go to a decision model.** System One is asked "same
product?" (yes/no, with a probability) and how the product relates to the
search: the same product, a different model, a different edition, or an
accessory or bundle.
- It **accepts** a match at P(same) ≥ 0.75 when it calls the product the
  same.
- It **drops** a match at P(same) ≤ 0.25 when it calls it something else.
- **Otherwise the match stays unsure.**
- **It can't overrule an edition word.** If the rules saw one (Absolute,
  Mini, for Mac), the model may drop the match but not accept it. Without
  that rule it accepted "Dyson Detect Absolute … V15" for "Dyson V15
  Detect", the one wrong product it let through.

On the rules' 17 unsure matches:

| | accepted | still unsure | dropped |
|---|---|---|---|
| same product | 2 | 2 | 0 |
| not the same | 0 | 12 | 1 |

Rules plus the decision model: same products accepted 59/61 (from 57), and
still 0 different products accepted. The 2 left unsure are "Mini" pages.

### Site recipes: learned, then reviewed

When a site needed the model to read the name or price, its product pages
are kept as samples in `.recipes/samples/`, which is not committed. Once a
site has 3 or more, a **recipe** is proposed. That's a small YAML file
saying where each field sits: an XPath, or a path into the page's embedded
JSON such as Walmart's `__NEXT_DATA__`. It's data, not code.

- **Learning.** For each field, it collects candidate locators from the
  samples, scores them by how many pages they read right (at least 75%),
  and breaks ties in favour of a typed value, a stable anchor (an id,
  `data-testid` or `itemprop`) and a short path. A field is kept only if
  it also reads a page the recipe wasn't built from. The extractor's own
  values are sometimes wrong (a model reading "44.5K ratings" as 44).
  Voting outvotes them, and the report shows every disagreement.
- **Fields.** Name, brand, model, codes (GTIN, MPN, SKU), price, list
  price, stock, condition, seller, shipping, rating, review count and the
  spec list. Stock and condition are read from wording or from codes in
  the embedded data (`IN_STOCK`, `InStock`, "Restored"). Shipping is
  learned only from values that read like shipping (a model sometimes
  puts "Out of stock" there). Specs are a list of name/value pairs: a JSON
  list of objects or a two-cell table. A model lists a few specs, often
  reworded, on some pages, so a spec list is kept when it holds half the
  known values (or two of them) on the pages that have any, and shows up
  on most pages.
- **Review** (`python -m chromint_llamaindex.recipes review HOST`). It shows
  each field's locator and value on every sample (✓ or ✗), where the value
  sits on the page, and what wasn't learned and why.
  - **Approve** moves the recipe to `sites/recipes/` and its pages to
    `tests/fixtures/recipes/`, with what the recipe reads on each as you
    approved it; `tests/test_recipes.py` checks them. You commit it.
  - **Reject** keeps the site from being proposed again.
  - **Proposals never run.**
- **Partial recipes.** A recipe needn't read everything. One that reads
  the price but not the name (Verizon, Razer) is marked as partial in
  the report: the model still reads those pages for the rest, and the
  recipe makes the price exact.
- **Staleness.** If an approved recipe stops finding the price or name on
  a page that has them (only the ones it reads), the run falls back to the generic steps and
  marks the recipe stale. That also archives the site's old samples, so
  the repair learns only from pages of the changed site. Once there are 3
  new ones, a repair proposal comes up for review. Approving it replaces
  the site's test pages. Tried live with a copy of the Walmart recipe
  broken the way a redesign would: 4 fresh Walmart pages fell back to the
  model with correct prices, the recipe was marked stale, and the repair
  relearned `priceInfo.currentPrice.price` and the `<h1>` name (plus the
  list price).
- **Rejections** expire after 30 days, in case the site changed.

### Approved recipes

| Site | Pages | Fields | Reads from | Reviewed |
|---|---|---|---|---|
| www.walmart.com | `/ip/…` product pages | name, brand, price, stock, condition, rating, review count, specs, currency | the `<h1>` and `__NEXT_DATA__` | 2026-12-11, 6 sample pages |
| www.staples.com | product pages | name, brand, model, MPN, SKU, price, condition, seller, rating, review count, specs (10–32), currency | the `<h1>` and `__NEXT_DATA__` | 2026-12-11, 5 pages |
| www.sweetwater.com | `/store/…` | name, brand, MPN, SKU, price, condition, currency | `product:*` meta tags and the page's init config | 2026-12-11, 4 pages |
| www.dell.com | `/en-us/…` | name, SKU, price | the hero section, `modelid` meta, `snp-product-data` | 2026-12-11, 4 pages |
| www.verizon.com | `/products/…` | price, rating (partial) | `data-testid` text and the reviews panel | 2026-12-11, 6 pages |
| www.razer.com | `/gaming-mice/…` | brand, price, rating, review count (partial) | the price block and Angular's `ng-state` JSON | 2026-12-11, 3 pages |

**Walmart** was the first recipe through the whole loop:
- **Samples:** 2 pages saved by comparison runs (Walmart needed the
  model), and 4 more from `recipes sample`, which follows sibling product
  links on the same site.
- **The recipe:** the proposal read all 6 pages right, including the one
  it wasn't built from. It reads the price from `priceInfo.currentPrice`,
  not from a promotional sentence that also contains it.
- **The extractor was wrong, not the recipe.** The model's review counts
  were off on some pages (44 for "44.5K"), and the recipe reads the exact
  `totalReviewCount` (44,571).
- **Stock, condition and specs** (relearned 2026-12-11): stock from
  `availabilityStatus`, condition from `gradingLabel` (open box, and
  "Restored" as refurbished), and the full spec list (20–24 per page)
  from `idml.specifications`. The first recipe left stock and condition
  out because the model's values disagreed; read as codes, they agree.
- **Effect:** a Walmart product page needs no model call at all. That's
  faster, free, and exact.

**The second batch** (2026-12-11) went through the same loop for nine
stores; five were approved. Turned down, with why:
- **GameStop:** its "stock" was a hidden field that reads out of stock on
  every page, and its price locator failed on the held-out page.
- **Logitech:** the price sits in a JavaScript object literal
  (`pricing:{list:99.99,sale:89.99}`), not JSON, and the price element
  carries only layout classes. There was nothing stable to learn.
- **Instant Pot:** the page's JSON-LD already gives the generic steps the
  price, so the recipe added only name and brand. Its first samples were
  products not for sale, priced 0.00 by Shopify; such pages are no
  longer kept as samples.
- **Target:** generated CSS class names, and over a proxy its pages show
  no price, so there were too few samples.

`tests/test_recipes.py` checks every approved recipe against the pages it
was reviewed with, so a recipe edit that breaks a field fails the tests.

#### Adding a recipe through the loop

Samples come in two ways: comparison runs keep every page the model had
to read, and `sample` fetches pages on purpose. For a new store:

```bash
R="python -m chromint_llamaindex.recipes"

# 1. Samples: a product page, plus up to 3 sibling product pages it links to.
#    If a site's links don't lead to siblings, give 3-5 product URLs one
#    at a time with --extra 0 (from a search, or the store's own listing).
$R sample https://www.sweetwater.com/store/detail/HD280Pro--sennheiser-hd-280-pro-closed-back-studio-and-live-monitoring-headphones
$R sample --extra 0 https://www.sweetwater.com/store/detail/ATHM20x--audio-technica-ath-m20x-closed-back-monitoring-headphones

# 2. Propose: learn on all samples but one, check on the one left out.
$R propose www.sweetwater.com        # -> .recipes/proposed/www.sweetwater.com.md

# 3. Review: every field, its locator and its value on every page (✓/✗),
#    then approve or reject. Approving moves the recipe into the package
#    and its pages into tests/fixtures/recipes/.
$R review www.sweetwater.com

# 4. Commit the recipe and its fixtures; the tests check them.
pytest tests/test_recipes.py
git add src/chromint_llamaindex/sites/recipes tests/fixtures/recipes

$R list                              # samples, proposals, approved, stale
```

Things to look for in a review: a field right on every training page but
wrong on the held-out one (not learned, and rightly), a value that is the
same on every page (a hidden template field, like GameStop's stock), and
locators on hashed class names (`styles_headlineXl__x1pvQ`), which break
with the next site build.

#### Parser or recipe?

A **recipe** fits when the page is a product page from one template and
each field sits at one place: an element, a meta tag, or a path in
embedded JSON (`__NEXT_DATA__`, `ng-state`, JSON-LD). That's most stores.
Recipes cost no code, are learned from pages and checked on one they
weren't built from, are reviewed as data, and are repaired the same way
when the site changes. The long tail of stores is recipe work.

Write a **parser** (Python, under `sites/`) when reading the page takes
logic, not a location:
- **Choices between values.** Amazon's buy box against "other sellers",
  a used offer shown first, a price in one of several layouts by A/B
  test. A recipe reads one place; it can't decide which offer counts.
- **Data a recipe can't address.** A JavaScript object literal (Logitech),
  values computed from several parts, text that must be parsed into
  structure (Amazon's review aspects, with mention counts and quotes, and
  the star histogram).
- **Pages that aren't one product.** Search results (Brave), listings,
  an API response.
- **A site the project leans on.** Amazon is read on nearly every run;
  a parser there is worth its upkeep, and its own tests pin it down.

Start with the loop. If the report shows a field that no single locator
reads right, or the fields that matter are the ones it can't learn, that
site needs a parser.

## Findings worth knowing

- **A minted session can hurt.** Amazon walls requests that replay the
  browser's `session-id`/`rxc` cookies over HTTP, and serves the page
  without them. So a walled replay drops its session and retries plain
  HTTP before opening a browser.
- **Claim the OS you're on.** Amazon walls a Windows Chrome identity sent
  from Linux, but not Linux or Android (also a Linux kernel). It looks like
  a TCP/IP-stack check. The HTTP identity defaults to the host's OS.
- **Passive checks pass by themselves; read late enough.** In Chrome,
  Cloudflare's check passed with no interaction but redirected after we'd
  already read "Verification successful". The browser step now waits for a
  challenge page to change. Etsy's first visit from a fresh IP challenged;
  a second visit in a new tab passed.
- **WebRTC behind a proxy.** Chrome sends WebRTC's UDP outside both HTTP and
  SOCKS5 proxies. `--force-webrtc-ip-handling-policy` was ignored by Chrome
  158. chromint's default `webrtc` evasion left only an mDNS host candidate
  (no public IP), so the browser step keeps it on.
- **Headless means Xvfb.** A mint runs real, headful Chrome by design, so
  the session records the identity that actually ran. On a server or for a
  windowless demo, wrap the command in `xvfb-run -a`.

## Setup

Python 3.11+, Linux (chromint's wheels), Google Chrome for the browser
rung, and Xvfb to run it without a window.

```bash
uv venv && uv pip install -e '.[dev]'
cp .env.example .env    # then fill it in
```

| Variable | |
|---|---|
| `CODIV_API_KEY` | codiv.ai key for the decision model (free tier). Without it, rules only. |
| `DEEPSEEK_API_KEY` | the agent's LLM. `DEEPSEEK_MODEL` overrides the model (default `deepseek-flash`); `EXTRACT_MODEL` the one that reads product pages (same default). |
| `CHROMINT_PROXY` | `http://user:pass@host:port`. Used only with `CHROMINT_USE_PROXY=1`. |
| `CHROMINT_OS` | the HTTP identity's OS (default: the host's). |
| `JUDGE_MODE` | `auto` (default), `decider` or `heuristic`. |
| `CHROMINT_DISPLAY` | Where Chrome's window goes: `xvfb` (a virtual screen of its own, started and stopped with the ladder; the default on Linux with Xvfb installed), `headless` (no window; the User-Agent is set to the windowed Chrome's), `screen` (your display). |
| `CHROMINT_RENDER_CHECK` | Which pages HTTP read are also loaded in the browser to learn whether their template needs it: `off`, `suspect` (default: pages flagged `partial`), `host`, `new` (see [Pages that need JavaScript](#pages-that-need-javascript-to-finish)). |
| `RENDER_MEMORY_DIR` | Where those per-template verdicts are kept. Default `.render-memory`. |
| `PERSONA_DIR` | Each host's GPU persona (WebGL vendor and renderer, canvas/audio noise seed): drawn the first time the browser opens the host, shown to it every time after, restarts included. Default `.personas`. |

Use a sticky proxy session that lasts at least as long as a saved session
(30 minutes), so a replay leaves from the IP it was minted on.

## Use

```python
from chromint_llamaindex.reader import ChromintWebReader
from chromint_llamaindex.tools import value_agent

async with ChromintWebReader() as reader:
    docs = await reader.aload_data(["https://www.amazon.com/dp/B09XS7JWHH"])
    print(docs[0].metadata["fetched_via"], docs[0].metadata["product_price"])

    agent = value_agent(reader)  # or make_tools(reader) for your own agent
    print(await agent.run(user_msg="Is the Sony WH-1000XM5 good value right now?"))
```

| Script | |
|---|---|
| `examples/value_agent.py "question"` | the agent, with each tool call and how each page was fetched |
| `examples/ladder_trace.py [URL ...]` | which rung got each page, and the judge's verdict |
| `examples/reader_demo.py [URL ...]` | the Documents and their metadata |
| `examples/compare.py "product"` | one product across stores, with budgets |
| `examples/judge_eval.py` | rules vs decision model on 12 pages, quickly |
| `eval/evaluate.py` | the full judge eval (see above) |
| `eval/hydration.py fetch\|expand\|label\|evaluate\|crawl` | HTTP vs browser on 826 pages: does the judge notice a partly rendered page, and what does each render-check policy catch and cost? |

For US prices: `CHROMINT_USE_PROXY=1 xvfb-run -a .venv/bin/python examples/value_agent.py "…"`.

### Many URLs at once

`aload_data` starts every URL at once and a `HostPool` meters them: at most
`max_concurrency` requests in flight (8), at most `per_host` per site (2),
and each site's requests start `host_interval` apart (0.5 s × a random
0.5–1.5) so they don't land on a fixed beat. A 429 or 503 backs that site
off for ~10 s. Connection errors (DNS, connect, timeouts) retry twice with
jittered exponential backoff; a host that doesn't resolve isn't sent to the
browser.

The browser step shares one Chrome: up to `browser_tabs` sites (3) load
in their own tabs at once, and each site mints once at a time. If five
Etsy URLs all hit a wall, the first mints a session and the other four
wait, then replay it instead of each opening a tab. One Chrome took three
tabs in 2.0 s that it took 2.3 s each to load one after another.

Each site gets its own browser context in that Chrome. The site's cookies
last from one tab to the next, session cookies included (the challenge
retry opens a new tab and needs them). When a saved session is dropped as
flagged, its context goes too: the next mint starts without the cookies
that got flagged, where a shared cookie jar would hand them back.

```python
from chromint_llamaindex.config import Settings
settings = Settings(max_concurrency=16, per_host=3, host_interval=0.3, browser_tabs=4)
async with ChromintWebReader(settings) as reader:
    docs = await reader.aload_data(urls)
```

On a mixed 12-URL batch that cut wall time little (7.3 s → 7.2 s: the
slowest site sets the pace), but six Amazon pages went from 9.6 s (one at a
time) to 5.3 s with 3 per host.

Tests (offline, on saved fixtures): `.venv/bin/python -m pytest -q`.

## Scope

A showcase, not a service. Out of scope on purpose: captcha solving and
clicking through challenges, logged-in scraping, and open-ended crawling.
Link following exists only inside `compare_product`: a few pages per store,
under a fixed budget, toward one product, obeying robots.txt. Generated
recipes never run before a person approves them.
