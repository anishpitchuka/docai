"""Uploaded files: on local disk, or in a private S3 bucket when S3_BUCKET is set.

Only this module knows which. Everything else asks for a local copy to read, because the PDF
tools need a real file on disk.
"""

import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import BinaryIO
from uuid import UUID

from app.config import settings


@lru_cache
def s3():
    import boto3  # only when a bucket is set, so running locally never loads the AWS library

    return boto3.client("s3", region_name=settings.aws_region)


def key(tenant_id: UUID, document_id: UUID) -> str:
    """Built only from our own ids, never the uploaded filename, so it cannot be steered."""
    return f"uploads/{tenant_id}/{document_id}.pdf"


def file_path(tenant_id: UUID, document_id: UUID) -> Path:
    return settings.upload_dir / str(tenant_id) / f"{document_id}.pdf"


def save(tenant_id: UUID, document_id: UUID, source: BinaryIO) -> None:
    if settings.s3_bucket:
        # S3 shows a file only once all of it has arrived, so there is no half to clean up.
        s3().upload_fileobj(source, settings.s3_bucket, key(tenant_id, document_id))
        return
    path = file_path(tenant_id, document_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("wb") as target:
            shutil.copyfileobj(source, target)
    except OSError:
        delete(tenant_id, document_id)
        raise


@contextmanager
def local_copy(tenant_id: UUID, document_id: UUID) -> Iterator[Path]:
    """A file to read while the `with` block runs. A copy from S3 is deleted afterwards."""
    if not settings.s3_bucket:
        yield file_path(tenant_id, document_id)
        return
    with tempfile.TemporaryDirectory(prefix="docai-") as folder:
        path = Path(folder) / f"{document_id}.pdf"
        s3().download_file(settings.s3_bucket, key(tenant_id, document_id), str(path))
        yield path


def delete(tenant_id: UUID, document_id: UUID) -> None:
    if settings.s3_bucket:
        s3().delete_object(Bucket=settings.s3_bucket, Key=key(tenant_id, document_id))
    else:
        file_path(tenant_id, document_id).unlink(missing_ok=True)
