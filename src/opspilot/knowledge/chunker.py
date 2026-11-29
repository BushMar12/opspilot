import hashlib
import json
import re

from collections.abc import Iterator
from typing import Literal

from opspilot.knowledge.models import PolicyChunk, PolicyDocument

H1 = re.compile(r"^#[ \t]+[^\n]*(?:\n|$)")

H2 = re.compile(r"^ {0,3}##[ \t]+([^\n]+)$", re.MULTILINE)

WORD = re.compile(r"\S+")

CHUNKER_VERSION = "v1"

def _sections(text: str) -> Iterator[tuple[str, int, int]]:
    title = H1.match(text)

    start = title.end() if title else 0

    section = "Overview"

    for heading in H2.finditer(text, start):
        yield section, start, heading.start()

        section = heading.group(1).strip()
        start = heading.end()

    yield section, start, len(text)

def _windows(text: str, start: int, end: int, max_words: int, overlap_words: int) -> Iterator[tuple[int, int, int]]:
    words = list(WORD.finditer(text, start, end))

    i = 0

    while i < len(words):
        j = min(i + max_words, len(words))

        yield (words[i].start(), words[j-1].end(), j - i)

        if j == len(words):
            break

        i = j - overlap_words

def chunk_document(document: PolicyDocument, *, max_words: int = 120, overlap_words: int = 20, strategy: Literal["section", "fixed"] = "section") -> list[PolicyChunk]:
    if (max_words <= 0 or not 0 <= overlap_words < max_words):
        raise ValueError("Require 0 <= overlap_words < max_words")

    if strategy not in ("section", "fixed"):
        raise ValueError("Unknown chunking strategy")

    text = document.content

    if strategy == "section":
        sections = _sections(text)

    else:
        title = H1.match(text)

        sections = iter([("Full document", title.end() if title else 0, len(text))])

    chunks: list[PolicyChunk] = []

    for section, start, end in sections:

        for left, right, count in _windows(text, start, end, max_words, overlap_words):
            index = len(chunks)

            identity = json.dumps(
                [
                    document.metadata.document_id,
                    document.metadata.version,
                    document.content_hash,
                    CHUNKER_VERSION,
                    strategy,
                    max_words,
                    overlap_words,
                    index,
                    left,
                    right
                ],
                ensure_ascii=False,
                separators=(",", ":")
            )

            chunk_id = "CHK-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()

            chunk = PolicyChunk(chunk_id=chunk_id, metadata=document.metadata, source_hash=document.content_hash, section=section, chunk_index=index, start_char=left, end_char=right, content=text[left:right], word_count=count)

            chunks.append(chunk)

    if not chunks:
        raise ValueError("Document contains no chunkable text")

    return chunks