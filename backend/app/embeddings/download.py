"""Pre-fetch the pinned model snapshots into the cache: `make download-models`.

This is the only code path that touches the network for models. After it runs,
everything else loads from the cache with local_files_only=True.
"""

import sys

from huggingface_hub import snapshot_download

from app.config import get_settings

# The Phase 3 reranker is fetched now too, so one download covers the whole app.
RERANKER_REPO = "Xenova/ms-marco-MiniLM-L-6-v2"
RERANKER_REVISION = "a09144355adeed5f58c8ed011d209bf8ee5a1fec"


def main() -> None:
    settings = get_settings()
    targets = [
        (settings.embedding_repo, settings.embedding_revision, None),
        (RERANKER_REPO, RERANKER_REVISION, ["*.json", "*.txt", "onnx/model.onnx"]),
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
