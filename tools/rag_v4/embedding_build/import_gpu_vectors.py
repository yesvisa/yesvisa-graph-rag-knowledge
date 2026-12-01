"""Validate an authorized ZeroGPU export, compare CPU parity, and persist FAISS.

Stop the local CPU builder before invoking this importer. The checkpoint is kept
under cpu_fallback_checkpoint so no completed CPU work is discarded.
"""
from __future__ import annotations
import argparse
import datetime as dt
import hashlib
import importlib.metadata
import json
from pathlib import Path
import shutil

import faiss
import numpy as np

REVISION = "5617a9f61b028005a4858fdac845db406aefb181"


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        while block := f.read(8 * 1024 * 1024):
            h.update(block)
    return h.hexdigest()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--vectors", type=Path, required=True)
    p.add_argument("--report", type=Path, required=True)
    p.add_argument("--corpus", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    report = json.loads(args.report.read_text())
    rows = [json.loads(x) for x in args.corpus.read_text().splitlines() if x.strip()]
    assert report.get("complete") is True
    assert report["model_id"] == "BAAI/bge-m3" and report["model_revision"] == REVISION
    assert report["corpus_sha256"] == sha(args.corpus)
    assert report["embeddings_sha256"] == sha(args.vectors)
    assert report["chunks"] == len(rows) and report["dimensions"] == 1024
    assert report["normalize_embeddings"] is True and report["model_weight_dtype"] == "float32"
    vectors = np.load(args.vectors, allow_pickle=False)
    assert vectors.shape == (len(rows), 1024) and vectors.dtype == np.float32
    assert np.isfinite(vectors).all() and np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-5)
    assert len({x["id"] for x in rows}) == len(rows)
    args.output.mkdir(parents=True, exist_ok=True)
    cp = args.output / "build_checkpoint.json"
    partial = args.output / "embeddings.inprogress.npy"
    parity = {"checked": False}
    if cp.exists() and partial.exists():
        checkpoint = json.loads(cp.read_text())
        assert checkpoint["configuration"]["corpus_sha256"] == report["corpus_sha256"]
        ids = checkpoint.get("completed_indices", list(range(checkpoint["completed_rows"])))
        if ids:
            cpu = np.load(partial, mmap_mode="r", allow_pickle=False)
            cosine = np.sum(cpu[ids] * vectors[ids], axis=1)
            parity = {"checked": True, "rows_compared": len(ids), "minimum_cosine": float(cosine.min()), "mean_cosine": float(cosine.mean())}
            assert cosine.min() >= 0.999, parity
            del cpu
        backup = args.output / "cpu_fallback_checkpoint"
        backup.mkdir(exist_ok=True)
        partial.replace(backup / partial.name)
        cp.replace(backup / cp.name)
    output_vectors = args.output / "embeddings.npy"
    if args.vectors.resolve() != output_vectors.resolve():
        shutil.copyfile(args.vectors, output_vectors)
    output_corpus = args.output / "chunks.jsonl"
    if args.corpus.resolve() != output_corpus.resolve():
        shutil.copyfile(args.corpus, output_corpus)
    faiss.omp_set_num_threads(2)
    index = faiss.IndexFlatIP(1024)
    index.add(vectors)
    index_path = args.output / "index.faiss"
    faiss.write_index(index, str(index_path))
    loaded = faiss.read_index(str(index_path))
    sample_ids = np.linspace(0, len(rows)-1, min(16, len(rows)), dtype=int)
    similarities, _ = loaded.search(vectors[sample_ids], 1)
    assert loaded.ntotal == len(rows) and np.allclose(similarities[:, 0], 1.0, atol=2e-5)
    final_report = args.output / "gpu_build_report.json"
    shutil.copyfile(args.report, final_report)
    manifest = {
        "model_id": "BAAI/bge-m3", "model_revision": REVISION,
        "corpus_sha256": report["corpus_sha256"], "chunks": len(rows),
        "dimensions": 1024, "max_tokens": 512,
        "max_actual_tokens": max(x["token_count"] for x in rows),
        "embedding_mode": "dense", "dtype": "float32", "model_weight_dtype": "float32",
        "normalize_embeddings": True, "pooling": "CLS",
        "distance": "cosine via normalized inner product", "index_type": "FAISS IndexFlatIP",
        "device": "cuda", "gpu_name": report["gpu_name"], "compute_backend": "Hugging Face ZeroGPU",
        "corpus_dataset_revision": report["dataset_revision"],
        "built_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "batch_size": report["batch_size"], "tf32_enabled": report["tf32_enabled"],
        "embedding_seconds": report["seconds"],
        "source_verification": "Source capture metadata is per chunk; embedding does not verify business facts",
        "package_versions": {**report["package_versions"], "faiss-cpu": importlib.metadata.version("faiss-cpu")},
        "artifacts": {p.name: {"bytes": p.stat().st_size, "sha256": sha(p)} for p in (output_corpus, output_vectors, index_path, final_report)},
        "validation": {"row_mapping_unique": True, "finite_vectors": True, "unit_norms": True,
                       "index_count": loaded.ntotal, "self_match_samples": len(sample_ids), "self_match_passed": True,
                       "cpu_gpu_parity": parity},
    }
    (args.output / "index_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"complete": True, "chunks": len(rows), "output": str(args.output), "cpu_gpu_parity": parity}))


if __name__ == "__main__":
    main()
