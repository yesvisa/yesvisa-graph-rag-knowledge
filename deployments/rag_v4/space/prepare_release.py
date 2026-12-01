"""Prepare the immutable Space release config after dataset upload returns a commit."""
import argparse
import hashlib
import json
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument("--dataset-revision", required=True)
p.add_argument("--index-dir", type=Path, required=True)
p.add_argument("--intents", type=Path, required=True)
args = p.parse_args()
mapping = {
    "index_manifest.json": (args.index_dir / "index_manifest.json", "yesvisa_rag_v4_index_manifest.json"),
    "index.faiss": (args.index_dir / "index.faiss", "yesvisa_rag_v4_index.faiss"),
    "chunks.jsonl": (args.index_dir / "chunks.jsonl", "yesvisa_rag_v4_chunks.jsonl"),
    "intents.jsonl": (args.intents, "yesvisa_rag_v4_intents.jsonl"),
}
config = {
    "release_version": "4.0",
    "dataset_repo": "yesvisa/taiwan-yesvisa-entity-dataset",
    "dataset_revision": args.dataset_revision,
    "files": {
        name: {"remote_name": remote, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        for name, (path, remote) in mapping.items()
    },
}
(Path(__file__).parent / "rag_v4_release.json").write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n")
print(json.dumps(config, ensure_ascii=False, indent=2))
