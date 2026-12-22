"""The two local models. Neither sends any text outside this machine.

The embedder turns text into a vector without knowing the question, so chunks are embedded
once, at upload. The reranker reads the question and a chunk together, which is more
accurate but far slower, so it only sees the few chunks that search has already found.
"""

from functools import cache

from sentence_transformers import CrossEncoder, SentenceTransformer

from app.config import settings

# The model was trained with this in front of questions, and nothing in front of passages.
QUESTION_PREFIX = "Represent this sentence for searching relevant passages: "


@cache
def embedder() -> SentenceTransformer:
    return SentenceTransformer(str(settings.model_dir / "embedder"), device="cpu")


@cache
def reranker() -> CrossEncoder:
    return CrossEncoder(str(settings.model_dir / "reranker"), device="cpu")


def count_tokens(text: str) -> int:
    """Length as the embedder sees it, without the two tokens it adds to every text."""
    return len(embedder().tokenizer.encode(text, add_special_tokens=False, verbose=False))


def embed_chunks(texts: list[str]) -> list[list[float]]:
    return embedder().encode(texts, normalize_embeddings=True, show_progress_bar=False).tolist()


def embed_question(question: str) -> list[float]:
    return (
        embedder()
        .encode(QUESTION_PREFIX + question, normalize_embeddings=True, show_progress_bar=False)
        .tolist()
    )


def relevance(question: str, texts: list[str]) -> list[float]:
    """One score per text. Higher is better, and only the order means anything."""
    return (
        reranker().predict([(question, text) for text in texts], show_progress_bar=False).tolist()
    )
