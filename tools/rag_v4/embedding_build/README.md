# YesVisa BGE-M3 dense index builder

This executable pipeline creates **real** BGE-M3 dense embeddings and a FAISS
`IndexFlatIP` vector index. It does not substitute a lexical index for embeddings.

## Encoder contract

- Model: `BAAI/bge-m3`
- Immutable revision: `5617a9f61b028005a4858fdac845db406aefb181`
- Dense output: 1,024 dimensions, float32, L2 normalized
- Pooling: the model's published sentence-transformers CLS pooling
- Similarity: inner product of unit vectors, equivalent to cosine similarity
- Maximum configured input: 512 tokens including special tokens
- Input queries need no instruction prefix, per the upstream BGE-M3 model card
- This build uses dense retrieval only; it does not claim to generate the model's
  optional learned sparse or ColBERT outputs

Source: <https://huggingface.co/BAAI/bge-m3>

## Reproduce

Create a Python 3.12 virtual environment. Install the CPU build of torch from the
official PyTorch wheel index, then install the pinned remaining requirements:

```sh
python -m venv .venv
.venv/bin/python -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.6.0
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python download_model.py
.venv/bin/python build_index.py --corpus chunks.jsonl --output rag_index --batch-size 4 --threads 8
.venv/bin/python query_index.py --index rag_index --query '台胞證自己辦'
```

Each JSONL row requires a unique `id`, a nonempty `text`, and `source_url`. Other
metadata is preserved. Optional `embedding_text` supplies a title-aware input
while retaining the source text separately. The builder rejects oversized
inputs instead of silently truncating them; chunk them with the supplied model's
tokenizer before running.

The index builder checkpoints each batch and resumes only when corpus hash and
model settings match. Its final manifest records input/output hashes, package
versions, token counts, normalization validation, row count and index readback.
The final artifacts are `chunks.jsonl`, `embeddings.npy`, `index.faiss`, and
`index_manifest.json`. Keep their row mapping together.

`download_model.py` retrieves the pinned upstream files and records SHA-256
hashes. The task's `model_download_manifest.json` additionally records the files
whose hashes were checked against the upstream Hugging Face LFS metadata.

The model weights, virtual environment, download cache, and temporary smoke
index are execution dependencies, not publication artifacts. Do not commit them.

## Published V4 execution

The final 4,096-row corpus was embedded on the owner's existing free Hugging Face
ZeroGPU Space using the same immutable BGE-M3 weights, CLS pooling, float32
arithmetic, and L2 normalization. TF32 was disabled. The GPU execution took
22.137 seconds on an NVIDIA RTX PRO 6000 Blackwell Server Edition MIG 2g.48gb.

The deployment uses sentence-transformers 6.3.0, transformers 5.10.1 and torch
2.13.0 because Gradio 6.31 requires a newer Hugging Face Hub library than the
isolated CPU environment. The completed GPU vectors were compared with 2,844
independently computed CPU rows: minimum cosine similarity 0.999962449, mean
1.0 at float32 reporting precision. The persisted FAISS index passed row-count,
shape, finite-value, unit-norm, hash and 16-sample self-match checks.

`gpu_build_report.json` and `index_manifest.json` record the exact build and
artifact hashes. `import_gpu_vectors.py` verifies this receipt and numeric parity
before publishing the FAISS index; it keeps the partial CPU checkpoint as an
execution backup. Exclude that backup from public release artifacts.

## Source limits

Embedding a page does not verify its prices, eligibility, business hours or
promises. Retrieval consumers must enforce each chunk's freshness and answer
eligibility fields. Index creation alone does not synchronize a deployed Space,
connect a LINE webhook, or train a foundation model.
