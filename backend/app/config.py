from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str
    jwt_secret: str = Field(min_length=32)
    jwt_minutes: int = 60
    upload_dir: Path
    max_upload_mb: int = 50
    max_pages: int = 1000
    # In characters. To be tuned with the eval.
    chunk_size: int = 2000
    chunk_overlap: int = 400


settings = Settings()
