"""The personal corpus index (plan section 18, Phase 5): retrieval from the owner's own files.

- ``store``: the index on disk, ``data/corpus/corpus.sqlite`` (chunks, BM25, vectors, manifest)
- ``sources``: which folders are indexed, and which files in them are never read
- ``chunkers``: structure-aware chunking per file type, never fixed-size windows
- ``indexer``: incremental indexing by mtime, then content hash

Nothing here is on the always-run path (invariant 5): indexing runs on a command or a
schedule, never inside a request.
"""
