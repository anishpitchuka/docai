FROM python:3.12-slim AS base
RUN apt-get update \
    && apt-get install -y --no-install-recommends poppler-utils tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.8.8 /uv /bin/uv
WORKDIR /srv
ENV PATH="/srv/.venv/bin:$PATH" PYTHONUNBUFFERED=1 LANGSMITH_TRACING=false UPLOAD_DIR=/data/uploads MODEL_DIR=/models
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-cache
COPY download_models.py ./
RUN python download_models.py /models
# A new volume mounted here copies this folder's owner, so the app user can write to it.
RUN useradd --system app && install -d -o app /data/uploads

FROM base AS test
RUN uv sync --frozen --no-cache
COPY . .
USER app
CMD ["pytest", "-p", "no:cacheprovider"]

FROM base
COPY . .
USER app
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
