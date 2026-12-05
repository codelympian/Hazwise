"""Pre-fetch the pinned model snapshots into the cache: `make download-models`.

This is the only code path that touches the network for models. After it runs,
everything else loads from the cache with local_files_only=True.
"""

import sys

from huggingface_hub import snapshot_download

from app.config import get_settings

# Only the files the reranker needs. The repo also holds eight alternative ONNX
# variants (~500 MB) that we don't use. Lookups pass the same patterns.
RERANKER_ALLOW_PATTERNS = ["*.json", "*.txt", "onnx/model.onnx"]


def main() -> None:
    settings = get_settings()
    targets = [
        (settings.embedding_repo, settings.embedding_revision, None),
        (settings.reranker_model, settings.reranker_revision, RERANKER_ALLOW_PATTERNS),
    ]
    for repo, revision, patterns in targets:
        print(f"Fetching {repo}@{revision[:12]} into {settings.model_cache_dir} ...")
        try:
            path = snapshot_download(
                repo, revision=revision, cache_dir=settings.model_cache_dir, allow_patterns=patterns
            )
        except Exception as exc:
            print(f"Download failed for {repo}: {exc}", file=sys.stderr)
            print("Check your internet connection, then run the command again.", file=sys.stderr)
            raise SystemExit(1) from exc
        print(f"  ok: {path}")


if __name__ == "__main__":
    main()
