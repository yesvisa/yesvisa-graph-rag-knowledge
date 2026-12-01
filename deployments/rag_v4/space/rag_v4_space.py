"""Read-only public access to the separately published YesVisa V4 vector index.

Assets are fetched from an immutable dataset commit and their hashes are checked
before a lazy-loaded CPU encoder is exposed. No credentials or customer data are
stored by this module. Existing Space endpoints keep their original behavior.
"""
from __future__ import annotations

import hashlib
import html
import json
import logging
import os
from pathlib import Path
import re
import threading
import urllib.request

BASE = Path(__file__).resolve().parent
RELEASE_FILE = BASE / "rag_v4_release.json"
_lock = threading.RLock()
_engine = None
_release = None
_log = logging.getLogger("yesvisa.rag_v4")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(8 * 1024 * 1024):
            h.update(block)
    return h.hexdigest()


def _read_release() -> dict:
    release = json.loads(RELEASE_FILE.read_text(encoding="utf-8"))
    if release.get("dataset_repo") != "yesvisa/taiwan-yesvisa-entity-dataset":
        raise ValueError("Unexpected RAG dataset repository")
    if not re.fullmatch(r"[0-9a-f]{40}", release.get("dataset_revision") or ""):
        raise ValueError("An immutable dataset revision is required")
    for local_name, item in release["files"].items():
        if local_name not in {"index_manifest.json", "index.faiss", "chunks.jsonl", "intents.jsonl"}:
            raise ValueError("Unsupported RAG artifact")
        if not re.fullmatch(r"yesvisa_rag_v4_[A-Za-z0-9_.-]+", item["remote_name"]):
            raise ValueError("Unexpected dataset filename")
        if not re.fullmatch(r"[0-9a-f]{64}", item.get("sha256") or ""):
            raise ValueError("Every artifact needs a SHA-256 checksum")
    if not {"index_manifest.json", "index.faiss", "chunks.jsonl"}.issubset(release["files"]):
        raise ValueError("Incomplete RAG release")
    return release


def _download(release: dict, cache_dir: Path, local_name: str, item: dict) -> None:
    path = cache_dir / local_name
    if path.is_file() and _sha256(path) == item["sha256"]:
        return
    url = (
        "https://huggingface.co/datasets/"
        f"{release['dataset_repo']}/resolve/{release['dataset_revision']}/{item['remote_name']}"
    )
    request = urllib.request.Request(url, headers={"User-Agent": "yesvisa-rag-v4/4.0"})
    temporary = path.with_suffix(path.suffix + ".download")
    size = 0
    try:
        with urllib.request.urlopen(request, timeout=90) as response, temporary.open("wb") as output:
            while block := response.read(4 * 1024 * 1024):
                size += len(block)
                if size > 512 * 1024 * 1024:
                    raise ValueError("RAG asset exceeds size limit")
                output.write(block)
        if _sha256(temporary) != item["sha256"]:
            raise ValueError(f"RAG asset checksum mismatch: {local_name}")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _get_engine():
    global _engine, _release
    with _lock:
        if _engine is not None:
            return _engine
        release = _read_release()
        cache_root = Path(os.environ.get("YESVISA_RAG_CACHE", str(Path.home() / ".cache/yesvisa-rag-v4")))
        cache_dir = cache_root / release["dataset_revision"]
        cache_dir.mkdir(parents=True, exist_ok=True)
        for local_name, item in release["files"].items():
            _download(release, cache_dir, local_name, item)
        from rag_v4_search_engine import RetrievalEngine
        engine = RetrievalEngine(
            index_dir=cache_dir,
            model_path=os.environ.get("BGE_M3_MODEL_PATH") or None,
            intent_path=cache_dir / "intents.jsonl",
            threads=max(1, min(8, int(os.environ.get("YESVISA_SEARCH_THREADS", "2")))),
        )
        _engine = engine
        _release = release
        return engine


def rag_v4_search(question: str, top_k: int = 5) -> dict:
    """Search captured official website paragraphs with real BGE-M3 vectors.

    Args:
        question: Public service question; do not include personal document data.
        top_k: Number of distinct source pages to return, from 1 to 8.
    Returns:
        Source excerpts, canonical URLs, retrieval scores and index provenance.
        This read-only search does not confirm eligibility, bookings or issue dates.
    """
    question = (question or "").strip()
    if not question or len(question) > 2000:
        return {"status": "invalid_query", "message": "請輸入 1 至 2,000 字的服務問題。", "hits": []}
    top_k = max(1, min(8, int(top_k)))
    try:
        with _lock:
            engine = _get_engine()
            hits = engine.search(question, top_k=top_k, include_reference=False, hybrid=True)
            return {
                "status": "ready", "api_version": "4.0", "read_only": True,
                "query": question, "hits": hits,
                "dataset_repo": _release["dataset_repo"],
                "dataset_revision": _release["dataset_revision"],
                "model_id": engine.manifest["model_id"],
                "model_revision": engine.manifest["model_revision"],
                "index_chunks": engine.manifest["chunks"],
                "index_built_at": engine.manifest["built_at"],
                "corpus_sha256": engine.manifest["corpus_sha256"],
                "message": "以下為官網擷取段落與來源；實際受理、費用與取件時間由門市確認。",
            }
    except ValueError as error:
        message = "問題過長，請縮短後再查詢。" if "Query exceeds" in str(error) else "官網查詢資料暫時無法載入，請稍後再試。"
        _log.warning("RAG V4 request unavailable: %s", type(error).__name__)
        return {"status": "unavailable", "message": message, "hits": []}
    except Exception as error:
        _log.warning("RAG V4 initialization/search failed: %s", type(error).__name__)
        return {"status": "unavailable", "message": "官網查詢暫時無法連線，請稍後再試。", "hits": []}


def rag_v4_status() -> dict:
    """Report configured index provenance without downloading model weights."""
    try:
        release = _read_release()
    except (OSError, ValueError, KeyError):
        return {"status": "not_configured", "ready": False, "model_loaded": False}
    return {
        "status": "loaded" if _engine else "configured",
        "ready": _engine is not None,
        "model_loaded": _engine is not None,
        "dataset_repo": release["dataset_repo"],
        "dataset_revision": release["dataset_revision"],
        "model_id": "BAAI/bge-m3", "dimensions": 1024,
        "index_chunks": _engine.manifest["chunks"] if _engine else None,
    }


def rag_v4_ui(question: str) -> str:
    result = rag_v4_search(question, 5)
    if result["status"] != "ready":
        return result["message"]
    hits = result["hits"]
    if any(hit.get("requires_human") for hit in hits):
        if any(hit.get("query_review_reason") == "named_branch_not_operating" for hit in hits):
            return "本次官網資料仍將新埔店列為待開幕；今天到店辦理前，請先向客服確認實際營業狀態與可受理門市。"
        return "這個取件安排需要門市確認。請提供預計到店日期與時間、最晚需要拿到證件的時間，以及希望的取件門市；目前不直接承諾取件日。"
    hits = [hit for hit in hits if hit.get("answer_eligible") is True]
    if not hits:
        return "目前沒有找到足夠相關的官網段落，請換個說法，或洽門市確認。"
    parts = [result["message"]]
    for hit in hits:
        title = html.escape(str(hit.get("title") or hit.get("page_title") or "官網說明"))
        source = hit["source_url"]
        text = html.escape(hit["text"])
        parts.append(f"### [{title}]({source})\n\n{text}")
    return "\n\n---\n\n".join(parts)
