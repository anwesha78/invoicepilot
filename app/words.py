"""Parse an 'amount in words' line (Indian lakh/crore and international million/billion) into a number."""
from __future__ import annotations

import re

SMALL = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
                                    "sixteen seventeen eighteen nineteen".split())}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
SCALES = {"hundred": 100, "thousand": 1_000, "lakh": 100_000, "lakhs": 100_000, "lac": 100_000, "crore": 10_000_000, "crores": 10_000_000,
          "million": 1_000_000, "billion": 1_000_000_000}
MAJOR = r"(?:rupees?|inr|rs\.?|euros?|eur|dollars?|usd|pounds?|gbp)"
MINOR = r"(?:paise|paisa|cents?|pence)"


def _int(words: list[str]) -> int | None:
    total, current, seen = 0, 0, False
    for w in words:
        if w in SMALL:
            current += SMALL[w]
        elif w in TENS:
            current += TENS[w]
        elif w == "hundred":
            current = max(current, 1) * 100
        elif w in SCALES:
            total += max(current, 1) * SCALES[w]
            current = 0
        elif w in ("and", ""):
            continue
        else:
            return None
        seen = True
    return total + current if seen else None


def words_to_amount(text: str | None) -> float | None:
    if not text:
        return None
    t = text.lower().replace("-", " ").replace(",", " ")
    t = re.sub(r"amount in words\s*:?", " ", t)
    t = re.sub(r"\b(only|say)\b", " ", t)
    t = re.sub(r"[^a-z ]", " ", t)
    t = re.sub(MAJOR, " ", t)
    parts = re.split(r"\band\b(?=[a-z ]*" + MINOR + r")", t)
    major = parts[0]
    minor = parts[1] if len(parts) > 1 else ""
    minor = re.sub(MINOR, " ", minor)
    major = re.sub(MINOR, " ", major)
    a = _int(major.split())
    if a is None:
        return None
    b = _int(minor.split()) if minor.strip() else 0
    return round(a + (b or 0) / 100, 2)
