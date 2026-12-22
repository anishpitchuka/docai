from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str
    jwt_secret: str = Field(min_length=32)
    jwt_minutes: int = 60
    # Off unless switched on, so that forgetting the setting is the safe mistake.
    allow_signup: bool = False
    upload_dir: Path
    # Empty keeps uploads in upload_dir, on this machine's own disk.
    s3_bucket: str = ""
    s3_region: str = "us-east-1"
    model_dir: Path = Path("/models")
    max_upload_mb: int = 50
    max_pages: int = 1000
    # In the embedding model's tokens. It reads at most 512, two of which it adds itself.
    chunk_tokens: int = 500
    chunk_overlap_tokens: int = 100
    # Finds more of the right pages, but takes seconds on a CPU. See the README.
    rerank: bool = True
    # How many chunks each search puts forward, and how many of those the reranker reads.
    search_candidates: int = 30
    rerank_candidates: int = 20
    # How many chunks the answer is written from.
    answer_passages: int = 5
    # If the best chunk's reranker score is below this, the answer is "not found". Set low, by
    # eval.not_found: any higher and it starts to refuse questions the documents do answer.
    min_relevance: float = -8.0
    # A document looks like a newer version of another when at least this share of the old
    # one's chunks have a chunk this similar in the new one. On the demo documents, real
    # replacements share 58% or more and unrelated documents 13% or less.
    version_chunk_similarity: float = 0.85
    version_shared_chunks: float = 0.4
    # "What changed" looks back over this many versions, reading this many chunks of each.
    compared_versions: int = 5
    compared_candidates: int = 8
    llm: Literal["mock", "nova"] = "mock"
    # "us." lets AWS run each request in any of a few US regions. Nova 2 Lite needs a prefix.
    nova_model: str = "us.amazon.nova-2-lite-v1:0"
    nova_region: str = "us-east-1"
    # For the whole service, not per tenant. Each question makes up to two calls.
    daily_model_calls: int = 500
    # For each user, counting both /ask and /search. Starts again on the hour.
    hourly_questions: int = 30
    hourly_uploads: int = 20
    # From one IP address in 15 minutes, right or wrong. An office may share one address.
    login_attempts: int = 20


settings = Settings()
