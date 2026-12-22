"""Recursive chunking: split at the most natural boundary that gives small enough pieces."""

# Paragraph, line, sentence, word, and as a last resort anywhere.
SEPARATORS = ("\n\n", "\n", ". ", " ", "")


def split(text: str, limit: int, separators: tuple[str, ...] = SEPARATORS) -> list[str]:
    """Cut text into pieces of at most `limit` characters. Joined, they equal the input."""
    if len(text) <= limit:
        return [text] if text else []
    separator, *finer = separators
    if not separator:
        return [text[i : i + limit] for i in range(0, len(text), limit)]
    *parts, last = text.split(separator)
    pieces = []
    for part in [*(part + separator for part in parts), last]:
        pieces += split(part, limit, tuple(finer))
    return pieces


def chunk(text: str, size: int, overlap: int) -> list[str]:
    """Pack pieces into chunks of up to `size`, repeating up to `overlap` between neighbours.

    Pieces are no longer than the overlap, so at least one always fits in it.
    """
    chunks: list[str] = []
    window: list[str] = []
    length = 0
    for piece in split(text.strip(), overlap):
        if length + len(piece) > size:
            chunks.append("".join(window).strip())
            while length > overlap or length + len(piece) > size:
                length -= len(window.pop(0))
        window.append(piece)
        length += len(piece)
    chunks.append("".join(window).strip())
    return [c for c in chunks if c]
