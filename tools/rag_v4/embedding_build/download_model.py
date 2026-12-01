"""Download only the official BGE-M3 dense model at a recorded immutable revision."""
from __future__ import annotations
import concurrent.futures
import hashlib
import json
import pathlib
import time
import urllib.request

REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
MODEL_ID = "BAAI/bge-m3"
ROOT = pathlib.Path(__file__).resolve().parent
DEST = ROOT / "model"
FILES = ["config.json", "config_sentence_transformers.json", "modules.json", "sentence_bert_config.json", "sentencepiece.bpe.model", "special_tokens_map.json", "tokenizer.json", "tokenizer_config.json", "1_Pooling/config.json", "pytorch_model.bin"]

def fetch(name: str) -> dict:
    path = DEST / name
    path.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://huggingface.co/{MODEL_ID}/resolve/{REVISION}/{name}"
    if not path.exists():
        temp = path.with_name(path.name + ".part")
        started = time.time()
        with urllib.request.urlopen(url, timeout=180) as response, temp.open("wb") as output:
            while block := response.read(8 * 1024 * 1024):
                output.write(block)
        temp.replace(path)
        print(json.dumps({"downloaded": name, "bytes": path.stat().st_size, "seconds": round(time.time()-started, 1)}), flush=True)
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while block := fh.read(8 * 1024 * 1024): h.update(block)
    return {"name": name, "bytes": path.stat().st_size, "sha256": h.hexdigest()}

if __name__ == "__main__":
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        files = list(pool.map(fetch, FILES))
    manifest = {"model_id": MODEL_ID, "revision": REVISION, "files": files}
    (ROOT / "model_download_manifest.json").write_text(json.dumps(manifest, indent=2))
    print(json.dumps({"complete": True, "model_dir": str(DEST), "revision": REVISION}), flush=True)
