"""Shared pure text helpers used across plugins (no plugin imports)."""
from __future__ import annotations

import re

_LANG_TAG_KEEP = "en|pl|es|de|fr|it|pt|ru|ja|ko|zh"
_NON_LANG_HTML_RE = re.compile(
    rf"</?(?!(?:lang(?::(?:{_LANG_TAG_KEEP}))?|(?:{_LANG_TAG_KEEP}))\b)[a-zA-Z][^>]*>",
    re.IGNORECASE,
)
_TABLE_SEP_LINE_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$")
_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0000FE0F"
    "]+",
    flags=re.UNICODE,
)


def strip_markdown_for_speech(text: str) -> str:
    """Clean markdown formatting, tables, and emojis so spoken output sounds natural while preserving <lang> tags."""
    if not text:
        return ""
    s = text.replace("\r\n", "\n")
    # Drop fenced code blocks
    s = re.sub(r"```[\s\S]*?```", " ", s)
    # Convert Markdown tables cleanly: drop separator lines (|---|---|) and join row cells with " — "
    cleaned_lines = []
    raw_lines = s.split("\n")
    for idx, line in enumerate(raw_lines):
        if _TABLE_SEP_LINE_RE.match(line):
            continue
        if "|" in line:
            # Drop the table header row immediately preceding a |---|---| separator (e.g. "| Hiszpański | Polski |")
            if idx + 1 < len(raw_lines) and _TABLE_SEP_LINE_RE.match(raw_lines[idx + 1]):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            cells = [c for c in cells if c]
            cleaned_lines.append(" — ".join(cells))
        else:
            cleaned_lines.append(line)
    s = "\n".join(cleaned_lines)
    # Replace markdown links [label](url) -> label and images ![alt](url) -> alt
    s = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    # Inline code `code` -> code
    s = re.sub(r"`([^`]+)`", r"\1", s)
    # Headings, blockquotes, list bullets
    s = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", s)
    s = re.sub(r"(?m)^\s*>\s?", "", s)
    s = re.sub(r"(?m)^\s*[-*+]\s+", "", s)
    # Bold / italic / strikethrough markers
    s = re.sub(r"(\*\*|__|\*|_|~~)", "", s)
    # Horizontal rules
    s = re.sub(r"(?m)^\s*[-*_]{3,}\s*$", "", s)
    # Strip non-language HTML tags (like <em>, <br>, <b>) while keeping <es>...</es> / <lang:xx>...</lang>
    s = _NON_LANG_HTML_RE.sub("", s)
    # Strip emojis & dingbats so TTS does not read symbols or glitch
    s = _EMOJI_RE.sub("", s)
    # Replace any remaining stray pipe symbols
    s = s.replace("|", ", ")
    # Collapse whitespace
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()
