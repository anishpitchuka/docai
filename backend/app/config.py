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
    # In characters. To be tuned with the eval.
    chunk_size: int = 2000
    chunk_overlap: int = 400
    # How many chunks each search puts forward, and how many of those the reranker reads.
    search_candidates: int = 30
    rerank_candidates: int = 20


settings = Settings()
