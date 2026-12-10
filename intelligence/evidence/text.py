"""Text helpers: normalisation, sentences, content stems, numbers, entities, polarity and modality cues."""
from __future__ import annotations

import re
import unicodedata

STOP = _STOP = frozenset(["a", "an", "and", "are", "as", "at", "be", "been", "being", "but", "by", "for", "from", "had", "has", "have", "he", "her", "his", "in", "into", "is", "it", "its", "of", "on", "or", "our", "she", "that", "the", "their", "them", "there", "these", "they", "this", "those", "to", "was", "were", "which", "who", "will", "with", "would", "you", "your", "not", "no", "nor", "also", "than", "then", "so", "if", "when", "where", "what", "while", "about", "after", "before", "over", "under", "between", "during", "per", "up", "out", "off", "more", "most", "other", "some", "any", "each", "both", "such", "only", "own", "same", "can", "could", "should", "may", "might", "must", "do", "does", "did"])
_NEG = re.compile(r"\b(?:not|no|never|none|neither|nor|without|cannot|can't|isn't|aren't|wasn't|weren't|didn't|doesn't|don't|hasn't|haven't|won't|"
                  r"denied|denies|deny|denying|refuted|rejected|dismissed|unable|no longer)\b", re.IGNORECASE)
_HEDGE = re.compile(r"\b(?:may|might|could(?!\s+not)|alleged|allegedly|claimed|claims|claim|reportedly|reported|unverified|unconfirmed|suspected|possible|"
                    r"possibly|potential|potentially|appears|apparently|likely|believed|purported|said to)\b", re.IGNORECASE)
_NUMWORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
             "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
             "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "hundred": 100, "dozen": 12}
_SCALE = {"thousand": 1e3, "k": 1e3, "million": 1e6, "m": 1e6, "mn": 1e6, "billion": 1e9, "bn": 1e9, "b": 1e9, "trillion": 1e12}
_NUM = re.compile(r"(?<![\w.])(\d{1,3}(?:[,  ]\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?:\s*(%|per\s?cent|thousand|million|billion|trillion|mn|bn|k|m|b)\b)?", re.IGNORECASE)
_WORDNUM = re.compile(r"\b(" + "|".join(_NUMWORDS) + r")(?:\s+(thousand|million|billion))?\b", re.IGNORECASE)
_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]


def norm(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "")
    t = t.replace(" ", " ").replace(" ", " ").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", t).strip()


def sentences(text: str) -> list[tuple[int, int]]:
    """Character ranges of sentences in ``text`` (already normalised by the caller)."""
    out, start = [], 0
    for m in re.finditer(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", text):
        out.append((start, m.start()))
        start = m.end()
    out.append((start, len(text)))
    return [(a, b) for a, b in out if b > a]


def stem(word: str) -> str:
    w = word.lower().strip("'\"")
    for suf in ("ations", "ation", "ings", "ing", "edly", "ed", "ies", "es", "ly", "ian", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def content_stems(text: str) -> set[str]:
    words = re.findall(r"[A-Za-z][A-Za-z'-]*|\d[\d.,]*", norm(text))
    return {stem(w) for w in words if w.lower() not in _STOP and len(w) > 1 and not w[0].isdigit()}


def numbers(text: str) -> set[float]:
    t = norm(text)
    out: set[float] = set()
    for m in _NUM.finditer(t):
        v = float(re.sub(r"[,\s]", "", m.group(1)))
        unit = (m.group(2) or "").lower().replace(" ", "")
        if unit in _SCALE:
            v *= _SCALE[unit]
        elif unit in ("%", "percent", "percent"):
            unit = "%"
        out.add(round(v, 6))
        if unit == "%":
            out.add(round(v, 6))
    for m in _WORDNUM.finditer(t):
        v = float(_NUMWORDS[m.group(1).lower()])
        if m.group(2):
            v *= _SCALE[m.group(2).lower()]
        out.add(v)
    return out


_EXPANSION = re.compile(r"((?:[A-Z][a-z]+\s+(?:of\s+(?:the\s+)?|and\s+|for\s+)?){2,8})\(([A-Z]{2,8})\)")


def entities(text: str) -> set[str]:
    """Named things (stemmed, lower-case): capitalised words not at a sentence start, and acronyms. A spelled-out form followed by its own
    acronym in brackets ("Office of ... (OAIC)") counts as the acronym."""
    t = norm(text)
    for m in _EXPANSION.finditer(t):
        initials = "".join(w[0] for w in m.group(1).split() if w[0].isupper())
        if initials == m.group(2):
            t = t.replace(m.group(0), f"({m.group(2)})")
    out: set[str] = set()
    for a, b in sentences(t):
        words = re.findall(r"[A-Za-z][A-Za-z'&-]*", t[a:b])
        for i, w in enumerate(words):
            if (w.isupper() and len(w) >= 2) or (i > 0 and w[0].isupper()):
                out.add(stem(w))
    return out


def clauses(text: str) -> list[str]:
    """Clause-sized pieces, so negation and hedging are judged where they occur and not across a whole sentence."""
    t = norm(text)
    return [c.strip() for c in re.split(r"[;:,]|\b(?:and|but|while|whereas|although|though|however|which|noting)\b", t) if len(c.split()) >= 2]


def months(text: str) -> set[str]:
    return {m for m in _MONTHS if re.search(rf"\b{m}\b", text, re.IGNORECASE)}


_ATTRIBUTION = re.compile(r"\b(?:said|says|say|stated|states|announced|announces|told|according to|argued|warned|noting|noted|insisted|promised|pledged)\b", re.IGNORECASE)


def attributed(text: str) -> bool:
    return bool(_ATTRIBUTION.search(norm(text)))


def negated(text: str) -> bool:
    return bool(_NEG.search(norm(text)))


def hedged(text: str) -> bool:
    return bool(_HEDGE.search(norm(text)))
