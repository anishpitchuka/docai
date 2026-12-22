import pytest

from app.chunking import chunk, split


def test_short_text_is_one_chunk_and_blank_text_is_none():
    assert chunk("  One short page. ", 2000, 400) == ["One short page."]
    assert chunk(" \n ", 2000, 400) == []


@pytest.mark.parametrize(
    "text",
    [
        "\n\n".join(f"Paragraph {i}. " + "Some words here. " * 20 for i in range(30)),
        "\n".join(f"line {i} of a page with no paragraphs" for i in range(300)),
        "x" * 9000,
    ],
    ids=["paragraphs", "lines", "no separators"],
)
def test_chunks_respect_the_size_overlap_and_lose_nothing(text):
    assert "".join(split(text, 400)) == text
    chunks = chunk(text, 2000, 400)
    assert len(chunks) > 1
    assert all(len(c) <= 2000 for c in chunks)
    # Walk the text: each chunk starts at or before the end of the previous one, less any
    # whitespace trimmed between them, and overlaps it by no more than the limit.
    end = 0
    for i, c in enumerate(chunks):
        start = text.find(c, max(0, end - 400))
        assert start != -1 and not text[end:start].strip()
        if i:
            assert 0 < end - start <= 400
        end = start + len(c)
    assert not text[end:].strip()


def test_chunks_end_at_sentences_rather_than_mid_word():
    text = "This sentence is here to be counted. " * 200
    assert all(c.endswith("counted.") for c in chunk(text, 2000, 400))
