# Voice-of-customer research: 2026-12-11

> What do customers love and hate about the Instant Pot Duo 7-in-1? We're designing a competing multicooker.

Run: `python examples/scenarios/run.py voice_of_customer "…"`, US proxy, 92 s, 7 tool calls.

## Answer

## Instant Pot Duo 7-in-1 (6 qt) — Amazon + two long-term sources

Amazon: 4.7★ from 187,075 ratings (84% 5★, 3% 1★); $92.75. Theownersay.com long-term owner report and Vegan Globetrotter's 5-year review added.

### Pain points, ranked by negative mentions
1. **Cooking results** ("cutting performance" aspect): 1,103 negative, 13% of 8,554 mentions. *"This works well but it's just too small for any recipe except rice."* The one weak spot inside Amazon's own data — tied to size/recipe fit.
2. **Functionality**: 997 negative (11%). Same theme — expectations unmet on specific functions.
3. **Ease of use**: 814 negative (8%). Confirmed off-Amazon: *"the learning curve on sealing and venting intimidates some first-timers"* (search snippet); Vegan Globetrotter lists *"learning curve… a bit tricky"* as a con after 5 years.
4. **Value for money**: 654 negative (13%).
5. **Cooking speed**: 604 negative (12%) — preheat time. Off-Amazon: *"takes 10–15 min to pressurize (recipes rarely mention this)"*.
6. **Cleaning + durability** — invisible on Amazon, dominant off it. Theownersay: reliability/durability raised by 39% of owner reports vs 23% across all pressure cookers; ease of cleaning 17% vs 3%. *"Error codes like 'Lid' and C6… unit failure after 13 months to 2 years."* Sealing ring *"stubbornly holds onto food odors"*; lid cleaning *"tedious."* Noise/steam 11% vs 3% baseline.
7. **Slow-cook function**: *"lacks the even heating and depth of flavor"* of a dedicated slow cooker (theownersay).

### What customers value
Enjoyment 99% positive (4,870 mentions) · Cooking insert/versatility 95% (4,181) · Ease of use 91% (9,054) · Functionality 89% (9,089) · Speed 88% (5,297) · Value 86% (5,029). Quotes: *"set it and forget it"*; *"perfect size… whole chicken, small enough so it doesn't take up too much counter space."*

### Shared weaknesses and differences
Amazon's positive picture and the owner-community picture diverge sharply: the top complaint there (electronics failing at 13–24 months) barely surfaces in Amazon aspects. Reliability, odor retention of the silicone ring, lid cleaning, and steam/cabinet moisture are the open gaps. Theownersay also notes older units last 5–10 years while newer ones fail sooner — a quality-consistency gap, plus *"advice to discard unfixable pots"* (repairability).

### Product implications
1. Ship a **repairable, serviceable electronics module** with a stated multi-year warranty — durability is the #1 owner complaint (39%) and Amazon's aspect data doesn't cover it, so it's uncontested.
2. **One-piece or dishwasher-basket lid** plus an odor-resistant (silicone-free or replaceable) seal — cleaning 17% vs 3% category baseline.
3. **Visible preheat countdown** and recipe times stated as total time — the 10–15 min pressurize gap drives 604 negative speed mentions.
4. **Fix the slow-cook mode** with true low-and-slow heating; don't market it as parity until it is.
5. **Address steam release**: quieter, directional vent — 11% vs 3% baseline; several mentions of damage to cabinets.

## Tool calls

1. `amazon_product({"url_or_asin": "Instant Pot Duo 7-in-1"})`
2. `web_search({"query": "Instant Pot Duo 7-in-1 problems long term review"})`
3. `web_search({"query": "Instant Pot Duo 7-in-1 6 quart amazon.com product page"})`
4. `read_url({"url": "https://theownersay.com/kitchen/pressure-cookers/instant-pot-duo-7-in-1-6-qt"})`
5. `amazon_product({"url_or_asin": "B00FLYWNYQ"})`
6. `read_url({"url": "https://discover.hubpages.com/food/Whats-wrong-with-the-Instant-Pot-IP-DU060-Pressure-Cooker"})`
7. `read_url({"url": "https://veganglobetrotter.com/instant-pot-duo-7-in-1-electric-pressure-cooker-review/"})`

## How each page was fetched

```
http     content                  7.6s  brave:__data.json
         https://search.brave.com/search?q=Instant+Pot+Duo+7-in-1+problems+long+term+review
http     content                  2.6s  brave:__data.json
         https://search.brave.com/search?q=Instant+Pot+Duo+7-in-1+6+quart+amazon.com+product+page
http     content                  3.8s  http:content
         https://theownersay.com/kitchen/pressure-cookers/instant-pot-duo-7-in-1-6-qt
http     content                  5.5s  http:content
         https://www.amazon.com/dp/B00FLYWNYQ
blocked  captcha_or_challenge    66.3s  http:access_denied → browser:captcha_or_challenge → browser:captcha_or_challenge
         https://discover.hubpages.com/food/Whats-wrong-with-the-Instant-Pot-IP-DU060-Pressure-Cook
http     content                  4.6s  http:content
         https://veganglobetrotter.com/instant-pot-duo-7-in-1-electric-pressure-cooker-review/
```
