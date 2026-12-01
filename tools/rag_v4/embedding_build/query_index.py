#!/usr/bin/env python3
"""Query the persisted FAISS index with the same pinned BGE-M3 encoder."""
from __future__ import annotations
import argparse
import json
import pathlib
import faiss
import torch
from sentence_transformers import SentenceTransformer


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--index", type=pathlib.Path, required=True)
    p.add_argument("--query", action="append", required=True)
    p.add_argument("--top-k", type=int, default=5)
    p.add_argument("--model-path", type=pathlib.Path, default=pathlib.Path(__file__).parent / "model")
    p.add_argument("--output", type=pathlib.Path)
    args = p.parse_args()
    torch.set_num_threads(2)
    faiss.omp_set_num_threads(2)
    manifest = json.loads((args.index / "index_manifest.json").read_text())
    model = SentenceTransformer(str(args.model_path), device="cpu", trust_remote_code=False)
    model.max_seq_length = manifest["max_tokens"]
    rows = [json.loads(x) for x in (args.index / "chunks.jsonl").read_text().splitlines() if x.strip()]
    index = faiss.read_index(str(args.index / "index.faiss"))
    encoded = model.encode(args.query, batch_size=4, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)
    scores, ids = index.search(encoded, min(args.top_k, len(rows)))
    results = [{"query": query, "results": [{"cosine_score": float(score), **rows[int(idx)]} for score, idx in zip(score_row, id_row) if idx >= 0]} for query, score_row, id_row in zip(args.query, scores, ids)]
    payload = json.dumps({"retrieval": "BGE-M3 dense / FAISS cosine", "model_revision": manifest["model_revision"], "results": results}, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(payload + "\n")
    else:
        print(payload)


if __name__ == "__main__":
    main()
