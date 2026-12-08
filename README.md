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
  challenge pages, a long page of real text. A System One model
  ([pplx-decider-v1.3](https://huggingface.co/perplexity-ai/pplx-decider-v1.3)
  on [codiv.ai](https://codiv.ai/)) answers the rest. It reads a compact
  summary of the response once and returns calibrated probabilities for "is
  this the real content?" and "what kind of page is this?" (content,
  captcha, access denied, login wall, empty JS shell, not found, error). It
  never writes text, so it can't go off-schema. If it's unavailable, the
  rules decide.
- **Ladder (`ladder.py`).** HTTP first. A browser only for kinds a browser
  can fix. One Chrome is shared across requests, and sessions are saved per
  host in `.sessions/` and replayed over HTTP afterwards.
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
made the response. They're not human labels yet: `eval/evaluate.py` writes
every case where labeler, rules and decider disagree on the ladder's action
(46) to `review.csv`, and corrections in `corrections.jsonl` override.

| Judge | Ladder action right (accept / escalate / stop) | 95% CI |
|---|---|---|
| Rules alone | 425/469 (90.6%) | 87.6–92.9% |
| Decision model alone | 457/469 (97.4%) | 95.6–98.5% |
| `auto` (rules, model when unsure) | 453/469 (96.6%) | 94.5–97.9% |

- **On the same responses, the model is right where the rules are wrong 34
  times, the reverse 2 times** (exact McNemar p = 2·10⁻⁸). Page-kind accuracy
  tells the same story: 89.6% vs 97.4%.
- **The gap is in the hard strata.** On the pages Brave ranked, all three
  score 99.3%. On `/login` probes, rules 80.7% vs model 95.2%; on the curated
  cases, 76.5% vs 97.1%. Rules mostly fail by calling a sign-in page an app
  shell (13; an unneeded browser launch) or content (9; a login form handed
  to the agent), and by taking a soft 404 for content (15).
- **The model's remaining misses** are mostly soft 404s: `/login` or a made-up
  path that silently redirects to the homepage (8), which is arguably content
  anyway. Labeler and model also split on two "Redirecting to sign in…"
  shells.
- **`auto` asks the model for 15% of responses** and gets 96.6%, close to
  the model alone without its cost on the other 85%. Hosted on codiv.ai a
  call takes 4.2 s median, so rules come first. Self-hosted on a GPU, the
  project reports 0.1–0.6 s.

Rebuild it: `eval/build_set.py` → `eval/fetch.py` → `eval/label.py` →
`eval/evaluate.py` (the data lands in `eval/data/`, not committed: it's
third-party HTML).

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
| `DEEPSEEK_API_KEY` | the agent's LLM. `DEEPSEEK_MODEL` overrides the model (default `deepseek-flash`). |
| `CHROMINT_PROXY` | `http://user:pass@host:port`. Used only with `CHROMINT_USE_PROXY=1`. |
| `CHROMINT_OS` | the HTTP identity's OS (default: the host's). |
| `JUDGE_MODE` | `auto` (default), `decider` or `heuristic`. |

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
| `examples/judge_eval.py` | rules vs decision model on 12 pages, quickly |
| `eval/evaluate.py` | the full judge eval (see above) |

For US prices: `CHROMINT_USE_PROXY=1 xvfb-run -a .venv/bin/python examples/value_agent.py "…"`.

### Many URLs at once

`aload_data` starts every URL at once and a `HostPool` meters them: at most
`max_concurrency` requests in flight (8), at most `per_host` per site (2),
and each site's requests start `host_interval` apart (0.5 s × a random
0.5–1.5) so they don't land on a fixed beat. A 429 or 503 backs that site
off for ~10 s. Connection errors (DNS, connect, timeouts) retry twice with
jittered exponential backoff; a host that doesn't resolve isn't sent to the
browser.

The browser step stays one tab at a time, and one mint per site: if five
Etsy URLs all hit a wall, the first mints a session and the other four
wait, then replay it instead of each opening Chrome.

```python
from chromint_llamaindex.config import Settings
settings = Settings(max_concurrency=16, per_host=3, host_interval=0.3)
async with ChromintWebReader(settings) as reader:
    docs = await reader.aload_data(urls)
```

On a mixed 12-URL batch that cut wall time little (7.3 s → 7.2 s: the
slowest site sets the pace), but six Amazon pages went from 9.6 s (one at a
time) to 5.3 s with 3 per host.

Tests (offline, on saved fixtures): `.venv/bin/python -m pytest -q`.

## Scope

A showcase, not a service. Out of scope on purpose: captcha solving and
clicking through challenges, logged-in scraping, and crawling (no link
following, no robots.txt handling, no persistent queue).
