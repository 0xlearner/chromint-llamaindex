"""Variants: colour, size and capacity, read from text and compared.

    want = Want.from_query("Instant Pot Duo 7-in-1 6 quart black")
    want.color, want.capacity      -> "black", "6 qt"
    want.base                      -> "Instant Pot Duo 7-in-1"
    want.check(product)            -> ("yes" | "no" | "unknown", why)

Capacity covers storage and volume (128 GB, 6 qt, 500 ml); size covers
clothing and shoe sizes and screen sizes (size 10, XL, 55 in).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

#: Colour names, longest first so "rose gold" wins over "gold".
COLORS = sorted({
    "black", "white", "silver", "gray", "blue", "red", "green", "yellow", "pink", "purple", "gold",
    "rose gold", "space gray", "space black", "midnight", "starlight", "graphite", "beige", "brown",
    "orange", "navy", "teal", "nickel", "copper", "bronze", "champagne", "sandstone", "platinum",
    "titanium", "cream", "ivory", "smoke", "pale gray", "lunar blue", "midnight blue", "neon",
    "stainless steel", "charcoal", "lavender", "mint", "coral", "burgundy", "olive", "tan", "khaki",
}, key=len, reverse=True)  # fmt: skip
_COLOR_RE = re.compile(r"\b(" + "|".join(re.escape(c) for c in COLORS) + r")\b")

_UNITS = {
    "gb": "gb", "tb": "tb", "mb": "mb", "qt": "qt", "quart": "qt", "quarts": "qt", "oz": "oz",
    "ounce": "oz", "ounces": "oz", "ml": "ml", "l": "l", "liter": "l", "litre": "l", "liters": "l",
    "litres": "l", "mah": "mah",
}  # fmt: skip
_CAPACITY_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*-?\s*(gb|tb|mb|quarts?|qt|ounces?|oz|ml|liters?|litres?|l|mah)\b")
_SIZE_RE = re.compile(r"\bsize\s*:?\s*(\d+(?:\.5)?|xxs|xs|s|m|l|xl|xxl|xxxl)\b|"
                      r"\b(\d{2,3}(?:\.\d)?)\s*(?:-?\s*inch(?:es)?|in\b|\")")  # fmt: skip
_CLOTHING = re.compile(r"\b(xxs|xs|xxl|xxxl|xl)\b")


def _lower(text: Any) -> str:
    return " ".join(str(text or "").lower().replace("grey", "gray").split())


def color_of(text: Any) -> str | None:
    m = _COLOR_RE.search(_lower(text))
    return m.group(1) if m else None


def capacity_of(text: Any) -> str | None:
    m = _CAPACITY_RE.search(_lower(text))
    if not m:
        return None
    n = m.group(1).rstrip("0").rstrip(".") if "." in m.group(1) else m.group(1)
    return f"{n} {_UNITS[m.group(2)]}"


def size_of(text: Any) -> str | None:
    t = _lower(text)
    if m := _SIZE_RE.search(t):
        return f"size {m.group(1)}" if m.group(1) else f"{m.group(2)} in"
    if m := _CLOTHING.search(t):
        return f"size {m.group(1)}"
    return None


def _same(kind: str, want: str, got: str | None) -> bool | None:
    if got is None:
        return None
    if kind == "color":
        g = _lower(got)  # "Yellow/Nickel" has yellow; "Midnight Blue" has blue
        return want in re.split(r"[^a-z ]+", g) or re.search(rf"\b{re.escape(want)}\b", g) is not None
    norm = {"capacity": capacity_of, "size": size_of}[kind]
    return (norm(got) or _lower(got)) == want


@dataclass
class Want:
    """The variant asked for; empty fields mean "any"."""

    base: str
    color: str | None = None
    size: str | None = None
    capacity: str | None = None

    @classmethod
    def from_query(cls, query: str, *, color: str | None = None, size: str | None = None,
                   capacity: str | None = None) -> Want:  # fmt: skip
        """Variant words in the query (or given explicitly); `base` is the
        query without them, for matching the product itself."""
        w = cls(query.strip(), color=color_of(color) or (_lower(color) if color else None),
                size=size_of(size) or (_lower(size) if size else None),
                capacity=capacity_of(capacity) or (_lower(capacity) if capacity else None))  # fmt: skip
        base = _lower(query)
        found_color = color_of(base)
        found_cap = _CAPACITY_RE.search(base)
        found_size = _SIZE_RE.search(base)
        if w.color is None and found_color:
            w.color = found_color
        if w.capacity is None and found_cap:
            w.capacity = capacity_of(found_cap.group(0))
        if w.size is None and found_size:
            w.size = size_of(found_size.group(0))
        for pattern in (rf"\b{re.escape(found_color)}\b" if found_color else None,
                        found_cap and re.escape(found_cap.group(0)), found_size and re.escape(found_size.group(0))):  # fmt: skip
            if pattern:
                base = re.sub(pattern, " ", base)
        w.base = " ".join(re.sub(r"\b(in|color|colour)\b\s*$", "", base).split()) or query.strip()
        # keep the user's casing for display
        if w.base.lower() == query.strip().lower():
            w.base = query.strip()
        return w

    def any(self) -> bool:
        return bool(self.color or self.size or self.capacity)

    def words(self) -> list[str]:
        """What a link to this variant would mention."""
        out = []
        if self.color:
            out.append(self.color)
        for v in (self.capacity, self.size):
            if v:
                out.append(v.removeprefix("size ").replace(" ", ""))
        return out

    def check(self, product: Any) -> tuple[str, str]:
        """("yes" | "no" | "unknown", why) for a product's variant."""
        if not self.any():
            return "yes", ""
        unknown, wrong = [], []
        for kind in ("color", "capacity", "size"):
            want = getattr(self, kind)
            if not want:
                continue
            got = getattr(product, kind, None)
            ok = _same(kind, want, got)
            if ok is None:
                unknown.append(kind)
            elif not ok:
                wrong.append(f"{kind} {got}, wanted {want}")
        if wrong:
            return "no", "; ".join(wrong)
        if unknown:
            return "unknown", f"{', '.join(unknown)} not shown"
        return "yes", ""

    def describe(self) -> str:
        return " · ".join(x for x in (self.color, self.capacity, self.size) if x) or "any"


def from_name(name: str | None) -> dict[str, str]:
    """Variant facts a product name carries ("... 6 Quart, Black")."""
    out = {}
    if name:
        colors = list(dict.fromkeys(_COLOR_RE.findall(_lower(name))))
        if colors:
            out["color"] = "/".join(colors)
        for kind, fn in (("capacity", capacity_of), ("size", size_of)):
            if v := fn(name):
                out[kind] = v
    return out
