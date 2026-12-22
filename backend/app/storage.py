"""Uploaded files on local disk. Only this module changes when files move to S3."""

import shutil
from pathlib import Path
from typing import BinaryIO
from uuid import UUID

from app.config import settings


def file_path(tenant_id: UUID, document_id: UUID) -> Path:
    """Built only from our own ids, never the uploaded filename, so it cannot be steered."""
    return settings.upload_dir / str(tenant_id) / f"{document_id}.pdf"


def save(tenant_id: UUID, document_id: UUID, source: BinaryIO) -> None:
    path = file_path(tenant_id, document_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("wb") as target:
            shutil.copyfileobj(source, target)
    except OSError:
        delete(tenant_id, document_id)
        raise


def delete(tenant_id: UUID, document_id: UUID) -> None:
    file_path(tenant_id, document_id).unlink(missing_ok=True)
