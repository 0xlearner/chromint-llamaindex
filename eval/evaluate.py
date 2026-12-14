"""Rules vs the System One decider vs both (auto), on the labeled eval set.

    python eval/evaluate.py

Judges every response three ways (decider answers are cached in
eval/data/decider.jsonl), then reports page-kind and ladder-action accuracy
with Wilson 95% intervals, an exact McNemar test for each pair, a breakdown
by stratum, and writes eval/data/review.csv: every response where the
labeler, the rules and the decider don't all agree on the action, or the
labeler wasn't sure. Human corrections go in eval/data/corrections.jsonl
({"url": ..., "label": ...}) and override the labeler's.

Decider answers are keyed by what the decider was shown (state and
questions), so changing either asks again.

    python eval/evaluate.py --mask-probes

swaps the made-up path's tell-tale words ("page-that-does-not-exist") for a
plausible slug before judging, so neither judge can read the answer off the
URL.
"""

from __future__ import annotations

import asyncio
import csv
import hashlib
import gzip
import json
import math
import sys
import time
from pathlib import Path

from chromint_llamaindex.config import Settings
from chromint_llamaindex.judge import QUESTIONS, ESCALATE, Judge, Observed, fallback, heuristic, state

DATA = Path(__file__).parent / "data"
#: What the missing-page probe's path says, and what --mask-probes says instead.
PROBE_TELL, PROBE_MASK = "-page-that-does-not-exist", "-winter-collection-2026"
#: What the ladder does with each kind.
ACTION = {kind: "escalate" for kind in ESCALATE} | {
    "content": "accept", "login_wall": "stop", "not_found": "stop",
}
#: Kinds that differ only in wording: a wall is a wall.
MERGE = {"captcha_or_challenge": "wall", "access_denied": "wall"}


def kind(k: str) -> str:
    return MERGE.get(k, k)


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return centre - half, centre + half


def mcnemar(a_right: list[bool], b_right: list[bool]) -> tuple[int, int, float]:
    """Exact two-sided McNemar: (only A right, only B right, p)."""
    b = sum(x and not y for x, y in zip(a_right, b_right))
    c = sum(y and not x for x, y in zip(a_right, b_right))
    n = b + c
    if n == 0:
        return b, c, 1.0
    tail = sum(math.comb(n, i) for i in range(min(b, c) + 1)) / 2**n
    return b, c, min(1.0, 2 * tail)


def shown(o: Observed) -> str:
    """A key for what the decider sees of `o`."""
    return hashlib.sha256(json.dumps([state(o), QUESTIONS], sort_keys=True).encode()).hexdigest()[:16]


async def decider_answers(rows: list[dict], obs: dict[str, Observed]) -> dict[str, dict]:
    path = DATA / "decider.jsonl"
    cached = [json.loads(x) for x in path.open()] if path.exists() else []
    by_key = {e["key"]: e for e in cached if "key" in e}
    cache = {r["url"]: by_key[shown(obs[r["url"]])] for r in rows if shown(obs[r["url"]]) in by_key}
    todo = [r for r in rows if r["url"] not in cache]
    if todo:
        print(f"asking the decider about {len(todo)} responses ...", flush=True)
    judge = Judge(Settings(judge_mode="decider"))
    gate = asyncio.Semaphore(3)

    async def one(r: dict) -> None:
        async with gate:
            for attempt in range(5):
                start = time.monotonic()
                try:
                    v = await judge.decide(obs[r["url"]])
                except Exception:  # 529 when busy: back off
                    await asyncio.sleep(5 * (attempt + 1))
                    continue
                entry = {"url": r["url"], "key": shown(obs[r["url"]]), "page_kind": v.page_kind, "ok": v.ok,
                         "p_content": v.p_content, "seconds": time.monotonic() - start}
                cache[r["url"]] = entry
                with path.open("a") as f:
                    f.write(json.dumps(entry) + "\n")
                return

    await asyncio.gather(*(one(r) for r in todo))
    await judge.aclose()
    return cache


def line(name: str, right: list[bool]) -> str:
    k, n = sum(right), len(right)
    lo, hi = wilson(k, n)
    return f"{name:9} {k:4}/{n:<4} {100 * k / n:5.1f}%  (95% CI {100 * lo:4.1f}–{100 * hi:4.1f}%)"


async def main() -> None:
    responses = {r["url"]: r for r in map(json.loads, gzip.open(DATA / "responses.jsonl.gz", "rt"))}
    labels = {x["url"]: x for x in map(json.loads, (DATA / "labels.jsonl").open())}
    corrections_path = DATA / "corrections.jsonl"
    if corrections_path.exists():
        for c in map(json.loads, corrections_path.open()):
            labels[c["url"]] = {**labels.get(c["url"], {}), **c, "confidence": "human"}
    rows = [responses[u] for u, x in labels.items() if x.get("label") and u in responses]
    mask = (lambda u: u.replace(PROBE_TELL, PROBE_MASK)) if "--mask-probes" in sys.argv else (lambda u: u)
    obs = {
        r["url"]: Observed(r["status"], mask(r["final_url"]), r["html"], r["markdown"], r.get("content_type"),
                           requested=mask(r["url"]))
        for r in rows
    }
    if "--mask-probes" in sys.argv:
        print(f"probe paths masked: {PROBE_TELL!r} -> {PROBE_MASK!r}")
    decided = await decider_answers(rows, obs)
    rows = [r for r in rows if r["url"] in decided]

    results = []
    for r in rows:
        o, truth = obs[r["url"]], labels[r["url"]]["label"]
        quick = heuristic(o)
        rules = (quick or fallback(o)).page_kind
        model = decided[r["url"]]["page_kind"]
        auto = quick.page_kind if quick else model
        results.append({"r": r, "truth": truth, "rules": rules, "decider": model, "auto": auto,
                        "unsure": quick is None})

    n = len(results)
    print(f"\n{n} labeled responses ({sum(labels[x['r']['url']].get('confidence') == 'human' for x in results)} human-checked)")
    by_truth: dict[str, int] = {}
    for x in results:
        by_truth[x["truth"]] = by_truth.get(x["truth"], 0) + 1
    print("labels:", dict(sorted(by_truth.items(), key=lambda kv: -kv[1])))

    for title, fn in (("page kind (captcha/denied merged)", kind), ("ladder action (accept/escalate/stop)", ACTION.get)):
        print(f"\n== {title} ==")
        right = {j: [fn(x[j]) == fn(x["truth"]) for x in results] for j in ("rules", "decider", "auto")}
        for j in right:
            print(line(j, right[j]))
        for a, b in (("rules", "decider"), ("rules", "auto")):
            only_a, only_b, p = mcnemar(right[a], right[b])
            print(f"  {a} vs {b}: only {a} right {only_a}, only {b} right {only_b}, McNemar p={p:.2g}")

    print("\n== action accuracy by stratum ==")
    for stratum in ("result", "missing", "login", "curated"):
        sub = [x for x in results if x["r"]["stratum"] == stratum]
        if sub:
            cells = []
            for j in ("rules", "decider", "auto"):
                k = sum(ACTION[x[j]] == ACTION[x["truth"]] for x in sub)
                cells.append(f"{j} {100 * k / len(sub):5.1f}%")
            print(f"{stratum:8} n={len(sub):3}  " + "   ".join(cells))

    unsure = [x for x in results if x["unsure"]]
    secs = [decided[x["r"]["url"]]["seconds"] for x in results]
    print(f"\nauto asked the decider for {len(unsure)}/{n} ({100 * len(unsure) / n:.0f}%); "
          f"decider latency median {sorted(secs)[len(secs) // 2]:.1f}s")
    print("\n== where each judge's action goes wrong (truth -> judged) ==")
    for j in ("rules", "decider", "auto"):
        errs: dict[str, int] = {}
        for x in results:
            t, g = ACTION[x["truth"]], ACTION[x[j]]
            if t != g:
                errs[f"{x['truth']}->{x[j]}"] = errs.get(f"{x['truth']}->{x[j]}", 0) + 1
        print(f"{j:8}", dict(sorted(errs.items(), key=lambda kv: -kv[1])))

    print("\n== false accepts (a non-content page handed over) / false refusals (content not accepted) ==")
    for j in ("rules", "decider", "auto"):
        fa = sum(ACTION[x[j]] == "accept" != ACTION[x["truth"]] for x in results)
        fr = sum(ACTION[x["truth"]] == "accept" != ACTION[x[j]] for x in results)
        print(f"{j:8} false accepts {fa:3}   false refusals {fr:3}")

    ps = [(decided[x["r"]["url"]]["p_content"], x["truth"] == "content") for x in results
          if decided[x["r"]["url"]].get("p_content") is not None]
    if ps:
        brier = sum((p - y) ** 2 for p, y in ps) / len(ps)
        ece = 0.0
        for lo, hi in ((0, .1), (.1, .3), (.3, .5), (.5, .7), (.7, .9), (.9, 1.01)):
            b = [(p, y) for p, y in ps if lo <= p < hi]
            if b:
                ece += len(b) / len(ps) * abs(sum(p for p, _ in b) / len(b) - sum(y for _, y in b) / len(b))
        wrong = sorted(round(p, 2) for p, y in ps if (p >= 0.5) != y)
        print(f"\n== decider calibration, P(content) ==\nBrier {brier:.3f}, ECE {ece:.3f}; "
              f"P(content) of its {len(wrong)} misses: {wrong}")

    review = [
        x for x in results
        if len({ACTION[x["truth"]], ACTION[x["rules"]], ACTION[x["decider"]]}) > 1
        or labels[x["r"]["url"]].get("confidence") == "low"
    ]
    with (DATA / "review.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["url", "status", "title", "text_start", "label", "label_confidence", "label_why",
                    "rules", "decider", "correct_label"])
        for x in review:
            r, lab = x["r"], labels[x["r"]["url"]]
            w.writerow([r["url"], r["status"], obs[r["url"]].title()[:80], " ".join(r["markdown"][:300].split()),
                        lab["label"], lab.get("confidence"), lab.get("why"), x["rules"], x["decider"], ""])
    print(f"\n{len(review)} responses to review in eval/data/review.csv")


if __name__ == "__main__":
    asyncio.run(main())
