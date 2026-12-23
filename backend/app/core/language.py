"""Shared language-name/code normalization helpers used across plugins."""
from __future__ import annotations

import re
from typing import List, Tuple

# Canonical language name + ISO-639-1 code + multilingual patterns for instant deterministic extraction
LANGUAGE_PATTERNS: List[Tuple[str, str, re.Pattern[str]]] = [
    ("Polish", "pl", re.compile(r"\b(?:polish|polsku|polski|polskim|po\s+polsku|język\s+polski|jezyk\s+polski)\b", re.I)),
    ("English", "en", re.compile(r"\b(?:english|angielsku|angielski|po\s+angielsku|inglés|ingles|englisch)\b", re.I)),
    ("German", "de", re.compile(r"\b(?:german|deutsch|niemiecku|niemiecki|alemán|aleman)\b", re.I)),
    ("French", "fr", re.compile(r"\b(?:french|français|francais|francusku|francuski|francés|frances)\b", re.I)),
    ("Ukrainian", "uk", re.compile(r"\b(?:ukrainian|українськ\w*|ukraińsku|ukraiński|ukrainsku|ukrainski)\b", re.I)),
    ("Italian", "it", re.compile(r"\b(?:italian|italiano|włosku|włoski|wlosku|wloski)\b", re.I)),
    ("Portuguese", "pt", re.compile(r"\b(?:portuguese|português|portugues|portugalsku|portugalski)\b", re.I)),
    ("Japanese", "ja", re.compile(r"\b(?:japanese|japońsku|japoński|日本語)\b", re.I)),
    ("Korean", "ko", re.compile(r"\b(?:korean|koreańsku|koreański|한국어)\b", re.I)),
    ("Chinese", "zh", re.compile(r"\b(?:chinese|mandarin|chińsku|chiński|中文)\b", re.I)),
]


def language_name_to_code(name: str) -> str:
    low = (name or "").strip().lower()
    if not low:
        return ""
    if len(low) == 2:
        return low
    for canon, code, pat in LANGUAGE_PATTERNS:
        if low == canon.lower() or pat.search(low):
            return code
    return ""
