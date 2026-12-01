"""Split document text into overlapping chunks along natural boundaries.

Policy documents are written as short lines and numbered clauses, so the unit of splitting is a line
(or a sentence when a line is very long). Units are packed greedily up to MAX_CHARS. The next chunk
starts with the last unit of the previous one (OVERLAP_UNITS), so a clause that depends on the line
before it still has that context.
"""

import re

MAX_CHARS = 700
OVERLAP_UNITS = 1
MAX_OVERLAP_CHARS = 250


def _units(text: str) -> list[str]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    units: list[str] = []
    for line in text.split("\n"):
        line = re.sub(r"[ \t]+", " ", line).strip()
        if not line:
            continue
        if len(line) <= MAX_CHARS:
            units.append(line)
            continue
        # Long paragraph (typical of PDFs): split into sentences, then hard-split anything still too long.
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            while len(sentence) > MAX_CHARS:
                cut = sentence.rfind(" ", 0, MAX_CHARS)
                cut = cut if cut > MAX_CHARS // 2 else MAX_CHARS
                units.append(sentence[:cut].strip())
                sentence = sentence[cut:].strip()
            if sentence:
                units.append(sentence)
    return units


def chunk_text(text: str) -> list[str]:
    units = _units(text)
    chunks: list[str] = []
    current: list[str] = []
    for unit in units:
        if current and len("\n".join(current + [unit])) > MAX_CHARS:
            chunks.append("\n".join(current))
            carry = current[-OVERLAP_UNITS:] if OVERLAP_UNITS else []
            if sum(len(u) for u in carry) > MAX_OVERLAP_CHARS:
                carry = []
            current = carry + [unit]
        else:
            current.append(unit)
    if current:
        chunks.append("\n".join(current))
    return chunks


def title_from_filename(filename: str) -> str:
    stem = re.sub(r"\.[A-Za-z0-9]+$", "", filename)
    return re.sub(r"[-_]+", " ", stem).strip() or filename
