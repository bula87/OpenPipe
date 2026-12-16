"""Explicit LLM-marked quick-reply extraction and zero-leak streaming filter.

When enabled on an LLM node for Studio Chat (`client_mode == "web_ui"`), the LLM
is instructed to append a single trailing marker ONLY when its reply ends with a
direct question or choice for the user:

    [[replies: Short reply 1 | Short reply 2 | Short reply 3]]

`QuickReplyStreamFilter` strips the marker transparently during token streaming
so raw tags never flash in the chat UI, never enter TTS audio, and never pollute
conversation history / memory.
"""
from __future__ import annotations

import re
from typing import List, Optional, Tuple

QUICK_REPLIES_SYSTEM_INSTRUCTION: str = """\
# OPTIONAL QUICK-REPLY CHIPS (CHAT UI ONLY)
- ONLY if your message ends with a direct question or explicit choice for the user, append ONE final line at the very end of your reply in this exact format:
  [[replies: Short reply 1 | Short reply 2 | Short reply 3]]
- Provide 2 to 4 short, natural reply options written in the SAME language as your closing question (each concise, ideally under 45 characters, ready for the user to tap and optionally edit before sending).
- ONLY propose direct answers to your closing question at the end of the message — NEVER pull vocabulary words, examples, grammar notes, or list items from earlier in your response.
- If your message does NOT end with a direct question or choice for the user, OMIT the [[replies: ...]] line completely.
- Never mention, quote, or explain the [[replies: ...]] syntax to the user."""

_BRACKET_FULL_RE = re.compile(r"\[\[\s*repl(?:y|ies)\s*:(.*?)\]\]", re.IGNORECASE | re.DOTALL)
_XML_FULL_RE = re.compile(r"<quick_replies\s*>(.*?)</quick_replies\s*>", re.IGNORECASE | re.DOTALL)
_BRACKET_OPEN_RE = re.compile(r"\[\[\s*repl(?:y|ies)\s*:", re.IGNORECASE)
_XML_OPEN_RE = re.compile(r"<quick_replies\s*>", re.IGNORECASE)
_INLINE_MD_RE = re.compile(r"(\*\*|__|~~|`)")
_LEADING_ENUM_RE = re.compile(r"^\s*(?:\d+[.)]|[A-Da-d][.)]|[-*•])\s+")

_MAX_CHIPS = 4
_MAX_CHIP_LEN = 90
_MAX_WS_HOLD = 4


def _clean_single_reply(raw: str) -> str:
    text = _INLINE_MD_RE.sub("", raw or "")
    text = _LEADING_ENUM_RE.sub("", text)
    text = " ".join(text.split()).strip()
    text = text.strip(" \t\r\n\"'„”«»")
    if not text or len(text) > _MAX_CHIP_LEN:
        return ""
    return text


def _parse_reply_body(body: str) -> List[str]:
    raw = (body or "").strip()
    if not raw:
        return []
    if "|" in raw:
        parts = raw.split("|")
    elif "\n" in raw:
        parts = raw.splitlines()
    elif ";" in raw:
        parts = raw.split(";")
    else:
        parts = [raw]

    out: List[str] = []
    seen: set[str] = set()
    for part in parts:
        cleaned = _clean_single_reply(part)
        if not cleaned:
            continue
        key = cleaned.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(cleaned)
        if len(out) >= _MAX_CHIPS:
            break
    return out


def extract_quick_replies(text: str) -> Tuple[str, List[str]]:
    """Strip explicit `[[replies: ...]]` / `<quick_replies>...</quick_replies>` blocks.

    Returns `(clean_text, replies)`.
    """
    if not text:
        return "", []

    found_raw: List[str] = []

    def _collect(match: re.Match[str]) -> str:
        found_raw.extend(_parse_reply_body(match.group(1)))
        return ""

    cleaned = _BRACKET_FULL_RE.sub(_collect, text)
    cleaned = _XML_FULL_RE.sub(_collect, cleaned)

    # Also strip any truncated unclosed marker at the very end of the reply
    for open_re in (_BRACKET_OPEN_RE, _XML_OPEN_RE):
        m = open_re.search(cleaned)
        if m:
            found_raw.extend(_parse_reply_body(cleaned[m.end():]))
            cleaned = cleaned[:m.start()]

    deduped: List[str] = []
    seen: set[str] = set()
    for item in found_raw:
        k = item.casefold()
        if k not in seen:
            seen.add(k)
            deduped.append(item)
            if len(deduped) >= _MAX_CHIPS:
                break

    if deduped or cleaned != text:
        cleaned = cleaned.rstrip()

    return cleaned, deduped


def _is_possible_marker_prefix(tail: str) -> bool:
    """Return True if `tail` could be an incomplete prefix of `[[replies:` or `<quick_replies>`."""
    if not tail:
        return False
    low = tail.lower()

    if low.startswith("["):
        if low == "[":
            return True
        if not low.startswith("[["):
            return False
        after = low[2:].lstrip(" \t")
        if not after:
            return True
        return "replies:".startswith(after) or "reply:".startswith(after)

    if low.startswith("<"):
        return "<quick_replies>".startswith(low)

    return False


def _find_hold_index(buf: str) -> int:
    """Return the index where `buf` should be held back as a potential marker prefix."""
    n = len(buf)
    if n == 0:
        return 0

    # Check if any suffix starting with '[' or '<' is a valid partial marker prefix
    search_start = max(0, n - 24)
    for idx in range(search_start, n):
        ch = buf[idx]
        if ch in ("[", "<") and _is_possible_marker_prefix(buf[idx:]):
            # Include immediately preceding short whitespace/newlines so stripping leaves no blank lines
            ws_idx = idx
            while ws_idx > 0 and buf[ws_idx - 1] in " \t\r\n" and (idx - ws_idx) < _MAX_WS_HOLD:
                ws_idx -= 1
            return ws_idx

    # Hold a short run of trailing whitespace/newlines at chunk end in case `[[replies:` arrives next
    ws_idx = n
    while ws_idx > 0 and buf[ws_idx - 1] in " \t\r\n" and (n - ws_idx) < _MAX_WS_HOLD:
        ws_idx -= 1
    return ws_idx


class QuickReplyStreamFilter:
    """Incremental zero-leak filter that strips `[[replies: ...]]` while streaming tokens."""

    def __init__(self) -> None:
        self._pending: str = ""
        self._in_tag: Optional[str] = None  # "brackets" | "xml" | None
        self._tag_buf: str = ""
        self._replies: List[str] = []
        self._emitted_parts: List[str] = []

    @property
    def replies(self) -> List[str]:
        return list(self._replies)

    @property
    def clean_text(self) -> str:
        return "".join(self._emitted_parts)

    def _add_replies(self, body: str) -> None:
        existing = {r.casefold() for r in self._replies}
        for item in _parse_reply_body(body):
            k = item.casefold()
            if k not in existing and len(self._replies) < _MAX_CHIPS:
                existing.add(k)
                self._replies.append(item)

    def feed(self, chunk: str) -> str:
        """Process the next token chunk and return the safe text ready to stream downstream."""
        if not chunk:
            return ""

        out_parts: List[str] = []
        if self._in_tag is not None:
            self._tag_buf += chunk
        else:
            self._pending += chunk

        while True:
            if self._in_tag is not None:
                if self._in_tag == "brackets":
                    close_idx = self._tag_buf.find("]]")
                    if close_idx == -1:
                        break
                    open_m = _BRACKET_OPEN_RE.match(self._tag_buf)
                    body_start = open_m.end() if open_m else 0
                    self._add_replies(self._tag_buf[body_start:close_idx])
                    remainder = self._tag_buf[close_idx + 2:]
                    self._tag_buf = ""
                    self._in_tag = None
                    if remainder:
                        self._pending += remainder
                        continue
                    break
                else:
                    close_m = re.search(r"</quick_replies\s*>", self._tag_buf, re.IGNORECASE)
                    if not close_m:
                        break
                    open_m = _XML_OPEN_RE.match(self._tag_buf)
                    body_start = open_m.end() if open_m else 0
                    self._add_replies(self._tag_buf[body_start:close_m.start()])
                    remainder = self._tag_buf[close_m.end():]
                    self._tag_buf = ""
                    self._in_tag = None
                    if remainder:
                        self._pending += remainder
                        continue
                    break

            # Normal mode: check if a full opening marker appeared in _pending
            m_br = _BRACKET_OPEN_RE.search(self._pending)
            m_xml = _XML_OPEN_RE.search(self._pending)
            match = None
            tag_kind = None
            if m_br and (not m_xml or m_br.start() <= m_xml.start()):
                match = m_br
                tag_kind = "brackets"
            elif m_xml:
                match = m_xml
                tag_kind = "xml"

            if match is not None and tag_kind is not None:
                before = self._pending[:match.start()].rstrip(" \t\r\n")
                if before:
                    out_parts.append(before)
                self._tag_buf = self._pending[match.start():]
                self._pending = ""
                self._in_tag = tag_kind
                continue

            # No full opening marker yet — flush guaranteed-safe prefix
            hold_idx = _find_hold_index(self._pending)
            if hold_idx > 0:
                out_parts.append(self._pending[:hold_idx])
                self._pending = self._pending[hold_idx:]
            break

        emitted = "".join(out_parts)
        if emitted:
            self._emitted_parts.append(emitted)
        return emitted

    def finish(self) -> Tuple[str, List[str]]:
        """Flush end-of-stream buffers; drops any unclosed trailing marker safely."""
        tail = ""
        if self._in_tag is not None:
            # Handle truncated marker at EOF cleanly without leaking raw markup
            open_re = _BRACKET_OPEN_RE if self._in_tag == "brackets" else _XML_OPEN_RE
            open_m = open_re.match(self._tag_buf)
            if open_m:
                self._add_replies(self._tag_buf[open_m.end():])
            self._tag_buf = ""
            self._in_tag = None

        if self._pending:
            cleaned_pending, extra_replies = extract_quick_replies(self._pending)
            for item in extra_replies:
                if item.casefold() not in {r.casefold() for r in self._replies} and len(self._replies) < _MAX_CHIPS:
                    self._replies.append(item)
            if self._replies:
                tail = cleaned_pending.rstrip(" \t\r\n")
            else:
                tail = cleaned_pending
            self._pending = ""

        if tail:
            self._emitted_parts.append(tail)
        return tail, list(self._replies)
