"""Ask System One whether a store's product is the one searched for, for
the matches the rules leave unsure ("QC Ultra" vs "QuietComfort Ultra",
a name without its brand, an edition word the rules can't weigh).
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from .config import Settings
from .judge import ask_decider
from .product import Product

RELATIONS = {
    "same": "The same product the shopper searched for. Another colour, size or capacity of it, "
            "or the same product under an abbreviated or reordered name, counts as the same.",
    "different_model": "A different model or product line, or another generation (e.g. 2nd Gen vs the original).",
    "different_edition": "The same line but another edition: Pro, Ultra, Mini, Max, for Mac, for Business, "
                         "Absolute/Extra bundles and the like.",
    "accessory_or_bundle": "An accessory, part, case or a bundle built around the product, not the product alone.",
}
QUESTIONS = {
    "same_product": {
        "type": "noul",
        "instructions": "Is the store's product the same product the shopper searched for "
                        "(any colour, size or capacity of it counts)?",
    },
    "relation": {"type": "choice", "instructions": "How does the store's product relate to the searched product?",
                 "criteria": RELATIONS},
}
#: P(same) at or above this promotes an unsure match; at or below DIFFERENT drops it.
SAME, DIFFERENT = 0.75, 0.25


@dataclass
class Decision:
    verdict: str  # likely | different | unsure
    p_same: float
    relation: str
    why: str


def state(query: str, p: Product) -> str:
    facts = [("Name", p.name), ("Brand", p.brand), ("Model", p.model), ("MPN", p.mpn), ("GTIN", p.gtin),
             ("Variant", " / ".join(x for x in (p.color, p.capacity, p.size) if x)), ("Page", p.url)]
    return f"Shopper searched for: {query}\n\nStore's product:\n" + "\n".join(f"{k}: {v}" for k, v in facts if v)


async def decide(query: str, p: Product, settings: Settings, http: httpx.AsyncClient,
                 may_promote: bool = True) -> Decision:
    """`may_promote=False` when the rules saw an edition word (Absolute,
    Mini, for Mac): the decider may then drop the match but not accept it,
    since in the eval it took "V15 Detect Absolute" for "V15 Detect"."""
    a = await ask_decider(http, settings, state(query, p), QUESTIONS)
    p_same = float(a["same_product"]["noul"])
    relation = a["relation"]["choice"]
    why = f"decider: {relation}, P(same)={p_same:.2f}"
    return Decision(verdict(p_same, relation, may_promote), p_same, relation, why)


def verdict(p_same: float, relation: str, may_promote: bool = True) -> str:
    """likely | different | unsure, from the decider's two answers."""
    if p_same >= SAME and relation == "same" and may_promote:
        return "likely"
    if p_same <= DIFFERENT and relation != "same":
        return "different"
    return "unsure"
