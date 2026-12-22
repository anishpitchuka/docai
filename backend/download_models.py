"""Runs while the image is built, so the app never needs the internet to load a model.

Each model is fixed to one commit. A different version would give different vectors, which
cannot be compared with the ones already stored.
"""

import sys

from huggingface_hub import snapshot_download

MODELS = {
    "embedder": ("BAAI/bge-small-en-v1.5", "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"),
    "reranker": (
        "cross-encoder/ms-marco-MiniLM-L6-v2",
        "233902d25c440f23af6f7d6e94d2946bac0bee0a",
    ),
}

for folder, (name, revision) in MODELS.items():
    snapshot_download(
        name,
        revision=revision,
        local_dir=f"{sys.argv[1]}/{folder}",
        allow_patterns=["*.json", "vocab.txt", "model.safetensors"],
    )
