from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str
    jwt_secret: str = Field(min_length=32)
    jwt_minutes: int = 60
    upload_dir: Path
    model_dir: Path = Path("/models")
    max_upload_mb: int = 50
    max_pages: int = 1000
    # In the embedding model's tokens. It reads at most 512, two of which it adds itself.
    chunk_tokens: int = 500
    chunk_overlap_tokens: int = 100
    # Reranking is slow on a CPU, and the eval has not shown a clear gain. See the README.
    rerank: bool = False
    # How many chunks each search puts forward, and how many of those the reranker reads.
    search_candidates: int = 30
    rerank_candidates: int = 20


settings = Settings()
