"""Recursive chunking: split at the most natural boundary that gives small enough pieces.

Sizes are measured by `count`, which the worker sets to the embedding model's own token
counter. The model ignores everything past its limit, and characters are a poor guide to
tokens: code uses far more of them than prose of the same length.
"""

from collections.abc import Callable

# Paragraph, line, sentence, word, and as a last resort anywhere.
SEPARATORS = ("\n\n", "\n", ". ", " ", "")


def split(
    text: str,
    limit: int,
    count: Callable[[str], int],
    separators: tuple[str, ...] = SEPARATORS,
) -> list[str]:
    """Cut text into pieces of at most `limit`. Joined, they equal the input."""
    if not text:
        return []
    if count(text) <= limit or len(text) == 1:
        return [text]
    separator, *finer = separators
    if not separator:
        middle = len(text) // 2
        halves = (text[:middle], text[middle:])
        return [piece for half in halves for piece in split(half, limit, count, separators)]
    *parts, last = text.split(separator)
    pieces = []
    for part in [*(part + separator for part in parts), last]:
        pieces += split(part, limit, count, tuple(finer))
    return pieces


def chunk(text: str, size: int, overlap: int, count: Callable[[str], int]) -> list[str]:
    """Pack pieces into chunks of up to `size`, repeating up to `overlap` between neighbours.

    Pieces are no longer than the overlap, so at least one always fits in it.
    """
    chunks: list[str] = []
    window: list[tuple[str, int]] = []
    length = 0
    for piece in split(text.strip(), overlap, count):
        piece_length = count(piece)
        if length + piece_length > size:
            chunks.append("".join(part for part, _ in window).strip())
            while length > overlap or length + piece_length > size:
                length -= window.pop(0)[1]
        window.append((piece, piece_length))
        length += piece_length
    chunks.append("".join(part for part, _ in window).strip())
    return [c for c in chunks if c]
