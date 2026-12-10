"""Text handling for talking to the 7Net AI (aivoice.py).

The same rules as 7Net's lib/voice-test-text.mjs, so an answer is cut and cleaned the same
way here as on the phone:

  take_sentences()   cuts the finished sentences off the front of a growing answer, so the
                     first one can be read aloud before the answer is complete
  for_speech()       removes what a voice should not read (markdown marks, links, table bars)
  other_guesses()    the recognizer's other readings of what was said, for 7Net to show the model
"""
from __future__ import annotations

import re

MAX_SPEAK_CHARS = 400
MIN_PIECE = 12
MAX_GUESSES = 3
GUESS_CHARS = 300


def for_speech(text: str) -> str:
    """What a voice should say for a piece of answer text."""
    t = str(text or "")
    t = re.sub(r"\[([^\]]+)\]\((?:[^)]+)\)", r"\1", t)          # [label](url) -> label
    t = re.sub(r"https?://\S+", "", t)                           # bare urls are dropped
    t = re.sub(r"`+", "", t)
    t = re.sub(r"\*\*|__", "", t)
    t = re.sub(r"(^|\s)[*_](?=\S)|(?<=\S)[*_](?=\s|$|[.,!?;:])", r"\1", t)
    t = re.sub(r"^\s{0,3}#{1,6}\s+", "", t, flags=re.M)
    t = re.sub(r"^\s*[-*•]\s+", "", t, flags=re.M)
    t = re.sub(r"^\s*\|?[\s:|-]{3,}\|?\s*$", "", t, flags=re.M)
    t = re.sub(r"\s*\|\s*", ", ", t)
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"(,\s*){2,}", ", ", t)
    t = re.sub(r"^[,\s]+|[,\s]+$", "", t)
    return t.strip()


def _cut_long(sentence: str, limit: int) -> list[str]:
    """One over-long sentence in pieces of at most `limit` characters, cut at a comma or a space."""
    out: list[str] = []
    rest = sentence
    while len(rest) > limit:
        at = rest.rfind(", ", 0, limit + 2)
        if at < limit / 2:
            at = rest.rfind(" ", 0, limit + 1)
        if at <= 0:
            at = limit
        out.append(rest[:at + 1].strip())
        rest = rest[at + 1:]
    if rest.strip():
        out.append(rest.strip())
    return out


def take_sentences(buffer: str, final: bool = False) -> tuple[list[str], str]:
    """The finished sentences at the front of `buffer`, and what is left.

    A sentence ends at . ! ? followed by white space, or at a line break. A full stop after a
    single capital ("U.E.E.") does not end one, and one between digits ("4.10") has no white
    space after it. A piece shorter than MIN_PIECE joins the next. With `final` the rest is
    taken too."""
    text = str(buffer or "")
    sentences: list[str] = []
    start = 0
    pending = ""

    def push(raw: str) -> None:
        nonlocal pending
        piece = ((pending + " " if pending else "") + raw.strip()).strip()
        if not piece:
            return
        if len(piece) < MIN_PIECE:
            pending = piece
            return
        pending = ""
        sentences.extend(_cut_long(piece, MAX_SPEAK_CHARS))

    for i, ch in enumerate(text):
        if ch == "\n":
            push(text[start:i])
            start = i + 1
            continue
        if ch not in ".!?":
            continue
        # The mark must be followed by white space that has already arrived.
        if i + 1 >= len(text) or not text[i + 1].isspace():
            continue
        if ch == ".":
            prev = text[i - 1] if i >= 1 else ""
            before = text[i - 2] if i >= 2 else " "
            if "A" <= prev <= "Z" and len(prev) == 1 and (before in " ." or i - 1 == start):
                continue
        push(text[start:i + 1])
        start = i + 1
    rest = text[start:]
    if final:
        push(rest)
        rest = ""
        if pending:
            sentences.append(pending)
    elif pending:
        # too short to speak alone: give it back so it joins the next sentence
        rest = pending + " " + rest.lstrip()
    return sentences, rest


def _same(text: str) -> str:
    return re.sub(r"[\W_]+", " ", str(text or "").lower()).strip()


def clean_guesses(guesses, best: str) -> list[str]:
    """Plain short strings, none equal to the best reading, at most MAX_GUESSES."""
    seen = {_same(best)}
    out: list[str] = []
    for g in guesses if isinstance(guesses, (list, tuple)) else []:
        if not isinstance(g, str):
            continue
        text = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]+", " ", g)).strip()[:GUESS_CHARS]
        key = _same(text)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(text)
        if len(out) >= MAX_GUESSES:
            break
    return out


def other_guesses(stretches: list[list[str]]) -> list[str]:
    """`stretches`: per recognized stretch its guesses, best first. Returns whole-question
    alternatives: the k-th guess of every stretch that has one, the best where it has none."""
    rows = [g for g in stretches or [] if isinstance(g, (list, tuple)) and g and isinstance(g[0], str)]
    if not rows:
        return []
    best = " ".join(g[0] for g in rows)
    most = max(len(g) for g in rows)
    out: list[str] = []
    for k in range(1, most):
        if len(out) >= MAX_GUESSES:
            break
        out.append(" ".join(g[k] if k < len(g) and isinstance(g[k], str) and g[k] else g[0] for g in rows))
    return clean_guesses(out, best)
