import pytest

from app.chunking import chunk, split
from app.config import settings
from app.ranking import count_tokens, embedder


def test_short_text_is_one_chunk_and_blank_text_is_none():
    assert chunk("  One short page. ", 2000, 400, len) == ["One short page."]
    assert chunk(" \n ", 2000, 400, len) == []


@pytest.mark.parametrize(
    "text",
    [
        "\n\n".join(f"Paragraph {i}. " + "Some words here. " * 20 for i in range(30)),
        "\n".join(f"line {i} of a page with no paragraphs" for i in range(300)),
        "".join(f"{i:05}" for i in range(1800)),
    ],
    ids=["paragraphs", "lines", "no separators"],
)
def test_chunks_respect_the_size_overlap_and_lose_nothing(text):
    assert "".join(split(text, 400, len)) == text
    chunks = chunk(text, 2000, 400, len)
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
    assert all(c.endswith("counted.") for c in chunk(text, 2000, 400, len))


@pytest.mark.parametrize(
    "text",
    [
        "The card-issuer shall close the account within seven working days. " * 100,
        ">>> r = requests.get('https://httpbin.org/get', params={'key1': None})\n" * 100,
        "{'a':[0x1f,0x8b]}," * 600,
        "Ifyouneedthatheadersetandyoudon'twanttoencodethedictyourself" * 80,
        "ग्राहक को सूचित किया जाएगा। " * 200,
        "각하" * 3000,
        "." * 5000,
    ],
    ids=["prose", "code", "code without spaces", "lost spaces", "hindi", "korean", "dots"],
)
def test_no_chunk_is_longer_than_the_embedder_reads(text):
    size, overlap = settings.chunk_tokens, settings.chunk_overlap_tokens
    chunks = chunk(text, size, overlap, count_tokens)
    # Counted by the model's tokenizer, including the two tokens it adds.
    lengths = [len(embedder().tokenizer.encode(c, verbose=False)) for c in chunks]
    assert max(lengths) <= embedder().max_seq_length
    assert "".join(split(text, overlap, count_tokens)) == text
    # A chunk from the middle is well filled, so the limit is not met by making tiny ones.
    assert len(chunks) < 3 or lengths[1] > size * 0.6
