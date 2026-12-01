#!/usr/bin/env python3
"""Build a reproducible, normalized BGE-M3 dense/FAISS index from source-backed JSONL.

All rows must carry an id, text and source_url. No fabricated vectors, summaries,
or silent tokenizer truncation are permitted. Batches checkpoint for safe resume.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib.metadata
import json
import pathlib
import shutil
import time

import faiss
import numpy as np
import torch
from sentence_transformers import SentenceTransformer

MODEL_ID = "BAAI/bge-m3"
REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
DEFAULT_MODEL = pathlib.Path(__file__).resolve().parent / "model"


def digest(path):
    h = hashlib.sha256()
    with pathlib.Path(path).open("rb") as fh:
        while block := fh.read(8 * 1024 * 1024):
            h.update(block)
    return h.hexdigest()


def write_json(path, value):
    path = pathlib.Path(path)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", type=pathlib.Path, required=True)
    parser.add_argument("--output", type=pathlib.Path, required=True)
    parser.add_argument("--model-path", type=pathlib.Path, default=DEFAULT_MODEL)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--max-tokens", type=int, default=512)
    args = parser.parse_args()
    if args.batch_size < 1 or args.threads < 1 or args.max_tokens > 8192:
        raise ValueError("Invalid encoder limits")
    args.output.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(args.threads)
    torch.set_num_interop_threads(1)
    faiss.omp_set_num_threads(args.threads)
    rows = [json.loads(line) for line in args.corpus.read_text().splitlines() if line.strip()]
    if not rows:
        raise ValueError("Corpus is empty")
    ids = [row["id"] for row in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate chunk IDs")
    if any(not row.get("text", "").strip() or not row.get("source_url") for row in rows):
        raise ValueError("Every chunk needs text and source_url")

    manifest_base = {
        "model_id": MODEL_ID, "model_revision": REVISION,
        "corpus_sha256": digest(args.corpus), "chunks": len(rows),
        "dimensions": 1024, "max_tokens": args.max_tokens,
        "embedding_mode": "dense", "dtype": "float32",
        "normalize_embeddings": True, "pooling": "CLS",
        "distance": "cosine via normalized inner product",
        "index_type": "FAISS IndexFlatIP", "device": "cpu",
    }
    checkpoint = args.output / "build_checkpoint.json"
    partial = args.output / "embeddings.inprogress.npy"
    start_at = 0
    completed_ids = set()
    if checkpoint.exists():
        previous = json.loads(checkpoint.read_text())
        if previous.get("configuration") != manifest_base:
            raise ValueError("Checkpoint belongs to another corpus/model; use a new output directory")
        start_at = previous["completed_rows"]
        completed_ids = set(previous.get("completed_indices", range(start_at)))
        if len(completed_ids) != start_at or any(i < 0 or i >= len(rows) for i in completed_ids):
            raise ValueError("Invalid checkpoint row mapping")
        if not partial.exists():
            if (args.output / "embeddings.npy").exists() and start_at == len(rows):
                partial = args.output / "embeddings.npy"
            else:
                raise ValueError("Checkpoint vector file is missing")
        vectors = np.lib.format.open_memmap(partial, mode="r+")
    else:
        vectors = np.lib.format.open_memmap(partial, mode="w+", dtype=np.float32, shape=(len(rows), 1024))

    print(json.dumps({"event": "loading_model", "model": MODEL_ID, "revision": REVISION, "resume_at": start_at}), flush=True)
    model = SentenceTransformer(str(args.model_path), device="cpu", trust_remote_code=False)
    model.max_seq_length = args.max_tokens
    texts = [row.get("embedding_text", row["text"]) for row in rows]
    lengths = [len(x) for x in model.tokenizer(texts, truncation=False, add_special_tokens=True)["input_ids"]]
    too_long = [{"id": ids[i], "tokens": n} for i, n in enumerate(lengths) if n > args.max_tokens]
    if too_long:
        write_json(args.output / "oversize_chunks.json", too_long)
        raise ValueError(f"{len(too_long)} chunks exceed {args.max_tokens} tokens; rechunk before embedding")
    print(json.dumps({"event": "encoding", "rows": len(rows), "max_actual_tokens": max(lengths), "batch_size": args.batch_size}), flush=True)
    started = time.monotonic()
    pending = sorted((i for i in range(len(rows)) if i not in completed_ids), key=lambda i: (-lengths[i], i))
    for offset in range(0, len(pending), args.batch_size):
        batch_ids = pending[offset:offset + args.batch_size]
        encoded = model.encode([texts[i] for i in batch_ids], batch_size=args.batch_size, show_progress_bar=False,
                               convert_to_numpy=True, normalize_embeddings=True, precision="float32")
        if encoded.shape != (len(batch_ids), 1024) or not np.isfinite(encoded).all():
            raise ValueError(f"Invalid embedding batch at {batch_ids}")
        vectors[batch_ids] = encoded
        vectors.flush()
        completed_ids.update(batch_ids)
        end = len(completed_ids)
        write_json(checkpoint, {"configuration": manifest_base, "completed_rows": end, "completed_indices": sorted(completed_ids)})
        if (offset + len(batch_ids)) % (args.batch_size * 10) == 0 or end == len(rows):
            seconds = time.monotonic() - started
            print(json.dumps({"event": "progress", "completed": end, "total": len(rows), "elapsed_seconds": round(seconds, 1), "new_rows_per_second": round((end-start_at)/seconds, 3)}), flush=True)

    norms = np.linalg.norm(vectors, axis=1)
    if not np.allclose(norms, 1, atol=1e-5):
        raise ValueError("Embeddings are not normalized")
    index = faiss.IndexFlatIP(1024)
    index.add(np.asarray(vectors))
    index_path = args.output / "index.faiss"
    faiss.write_index(index, str(index_path))
    loaded = faiss.read_index(str(index_path))
    sample_ids = np.linspace(0, len(rows)-1, min(8, len(rows)), dtype=int)
    distances, _ = loaded.search(np.asarray(vectors[sample_ids]), 1)
    if not np.allclose(distances[:, 0], 1, atol=2e-5):
        raise ValueError("Index round-trip cosine self-match failed")
    del vectors
    final_vectors = args.output / "embeddings.npy"
    if partial != final_vectors:
        partial.replace(final_vectors)
    final_corpus = args.output / "chunks.jsonl"
    if args.corpus.resolve() != final_corpus.resolve():
        shutil.copyfile(args.corpus, final_corpus)
    manifest = {**manifest_base,
        "built_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "source_verification": "Source capture metadata is per chunk; embedding does not verify business facts",
        "max_actual_tokens": max(lengths), "batch_size": args.batch_size, "cpu_threads": args.threads,
        "batch_scheduling": "length_descending_with_original_row_mapping",
        "package_versions": {p: importlib.metadata.version(p) for p in ("torch", "sentence-transformers", "transformers", "faiss-cpu", "numpy")},
        "artifacts": {p.name: {"bytes": p.stat().st_size, "sha256": digest(p)} for p in (final_corpus, final_vectors, index_path)},
        "validation": {"row_mapping_unique": True, "finite_vectors": True, "unit_norms": True, "index_count": loaded.ntotal, "self_match_samples": len(sample_ids), "self_match_passed": True},
    }
    write_json(args.output / "index_manifest.json", manifest)
    print(json.dumps({"event": "complete", "rows": len(rows), "dimensions": 1024, "output": str(args.output), "manifest": str(args.output / "index_manifest.json")}), flush=True)


if __name__ == "__main__":
    main()
