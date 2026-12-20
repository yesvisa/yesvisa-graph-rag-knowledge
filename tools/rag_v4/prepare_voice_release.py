#!/usr/bin/env python3
"""Rebuild a candidate using existing V4 tools. Explicit invocation only.

No changes to live Space, official pages, existing dataset revision, or LINE.
Keep artifacts in a new work directory. Stop on missing current owner evidence.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unicodedata
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

REPO = Path(__file__).resolve().parents[2]
BASE = "https://yesvisa.org"
INTENTS = REPO / "datasets/v4/intent-retrieval.draft.jsonl"
GRAPH = REPO / "datasets/v4/knowledge/knowledge.json"
MODEL_ID = "BAAI/bge-m3"
MODEL_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"


def norm(value):
    return "".join(c for c in unicodedata.normalize("NFKC", value).lower().replace("臺", "台") if c.isalnum())


def read_jsonl(path):
    return [json.loads(s) for s in path.read_text(encoding="utf-8").splitlines() if s.strip()]


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1024 * 1024):
            h.update(block)
    return h.hexdigest()


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def validate_voice(knowledge, graph, intents, corpus=None):
    source = knowledge["voice_answer_source"]
    refs = source["voice_faq_refs"]
    assert knowledge["organization"]["id"] == BASE + "/#organization"
    assert len(knowledge["services"]) == 19
    assert len(knowledge["branches"]) == 8
    assert knowledge["branch_directory_status"]["operating_count"] == 8
    assert source["faq_count"] == len(refs) == 19
    assert len({r["source_url"] for r in refs}) == 19
    assert sum(len(r["spoken_query_aliases"]) for r in refs) == 49
    assert sum(len(r["contextual_followups"]) for r in refs) == 52
    assert len(intents) == len(graph["topic_index"]) == 19
    assert len({r["id"] for r in intents}) == 19
    service_ids = {r["id"] for r in knowledge["services"]}
    assert all(set(r["related_service_ids"]) <= service_ids for r in refs)
    from retrieval_runtime.search import IntentRouter
    router = IntentRouter(INTENTS)
    tests = []
    graph_refs = {}
    for topic in graph["topic_index"]:
        for r in topic.get("voice_faq_sources", []):
            graph_refs[r["source_url"]] = (topic["source_url"], r)
    assert set(graph_refs) == {r["source_url"] for r in refs}
    for r in refs:
        expected, g = graph_refs[r["source_url"]]
        assert g["question"] == r["question"]
        assert g["spoken_query_aliases"] == r["spoken_query_aliases"]
        for phrase in r["spoken_query_aliases"]:
            actual, matched = router.match(phrase)
            tests.append({"query": phrase, "expected": expected, "actual": actual, "passed": actual == expected})
    for phrase in ("辦台胞證哪一家最快", "台胞證哪家最快拿得到"):
        expected = BASE + "/taiwan-compatriot-permit/urgent/"
        actual, matched = router.match(phrase)
        tests.append({"query": phrase, "expected": expected, "actual": actual, "passed": actual == expected})
    assert len(tests) == 51 and all(t["passed"] for t in tests)
    result = {"voice_questions": 19, "standalone_queries": 49, "contextual_followups": 52,
              "route_checks": tests, "route_checks_passed": 51, "vector_build_verified": False}
    if corpus is not None:
        voice_rows = [r for r in corpus if r["source_url"].rstrip("/") == BASE + "/ai"]
        voice_text = [norm(" ".join(r.get("heading_path", []) + [r.get("text", "")])) for r in voice_rows]
        missing = [r["question"] for r in refs if not any(norm(r["question"]) in s for s in voice_text)]
        assert not missing, ("missing voice questions from refreshed corpus", missing)
        xinpu = [r for r in corpus if r["source_url"].rstrip("/") == BASE + "/chain-store/xinpu"]
        assert xinpu and any(r.get("operating_status") == "operating" and r.get("answer_eligible") for r in xinpu)
        assert not any(r.get("operating_status") == "planned" and r.get("answer_eligible") for r in corpus)
        result["corpus_coverage"] = {"voice_questions_found": 19, "xinpu_current_owner_eligible": True, "chunks": len(corpus)}
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--workdir", type=Path, required=True)
    p.add_argument("--model-path", type=Path, required=True, help="Existing verified fixed-revision BGE-M3 model directory")
    p.add_argument("--threads", type=int, default=4)
    p.add_argument("--batch-size", type=int, default=4)
    p.add_argument("--build", action="store_true", help="Explicitly permit local embedding compute. Omit for corpus/route preflight only.")
    args = p.parse_args()
    work = args.workdir.resolve()
    if work.exists():
        raise SystemExit("Choose a new work directory; no old snapshots may be overwritten.")
    if not args.model_path.is_dir():
        raise SystemExit("Prepare the pinned BGE-M3 model using the existing model downloader first.")
    work.mkdir(parents=True)
    os.environ["YESVISA_RAG_EXTRACT_DIR"] = str(work / "wp_extract")
    os.environ["YESVISA_REPO_DIR"] = str(REPO)
    os.environ["PYTHONPATH"] = str(REPO / "deployments/rag_v4")
    sys.path.insert(0, os.environ["PYTHONPATH"])
    # Fetch only the public first-party canonical knowledge snapshot.
    request = Request(BASE + "/knowledge.json", headers={"Accept": "application/json", "User-Agent": "YesVisa-KnowledgeIndexer/4.0"})
    with urlopen(request, timeout=30) as response:
        if response.status != 200 or urlsplit(response.geturl()).hostname != "yesvisa.org":
            raise ValueError("Unexpected canonical source")
        raw = response.read(8 * 1024 * 1024 + 1)
    if len(raw) > 8 * 1024 * 1024:
        raise ValueError("Unexpected source size")
    knowledge = json.loads(raw)
    snapshot = work / "knowledge.current.json"
    snapshot.write_bytes(raw)
    graph = json.loads(GRAPH.read_text(encoding="utf-8"))
    intents = read_jsonl(INTENTS)
    result = validate_voice(knowledge, graph, intents)
    write(work / "voice-preflight.json", result)

    def run(relative, *argv):
        subprocess.run([sys.executable, str(REPO / relative), *map(str, argv)], cwd=REPO, check=True)

    run("tools/rag_v4/extract_public.py")
    run("tools/rag_v4/extract_additional.py")
    run("tools/rag_v4/audit_conflicts.py")
    run("tools/rag_v4/audit_schema.py")
    # Do not run the historical graph-reconstruction script: it hardcodes the
    # previous seven-branch lifecycle and would discard reviewed voice routing.
    corpus_dir = work / "corpus"
    run("tools/rag_v4/build_corpus.py",
        "--source-dir", work / "wp_extract/public",
        "--post-inventory", work / "site_api/posts-1.json",
        "--conflicts", work / "wp_extract/conflicts.json",
        "--current-knowledge", snapshot,
        "--tokenizer", args.model_path.resolve(),
        "--output", corpus_dir,
        "--max-tokens", 480, "--overlap-tokens", 48)
    chunks = corpus_dir / "chunks.jsonl"
    result = validate_voice(knowledge, graph, intents, read_jsonl(chunks))
    result["source_sha256"] = sha(snapshot)
    result["candidate_corpus_sha256"] = sha(chunks)
    result["candidate_intent_sha256"] = sha(INTENTS)
    write(work / "voice-preflight.json", result)
    if not args.build:
        print("Corpus preflight complete; no new vector index or live deployment yet.")
        return
    index_dir = work / "index"
    run("tools/rag_v4/embedding_build/build_index.py",
        "--corpus", chunks, "--output", index_dir, "--model-path", args.model_path.resolve(),
        "--batch-size", args.batch_size, "--threads", args.threads, "--max-tokens", 512)
    manifest = json.loads((index_dir / "index_manifest.json").read_text())
    assert manifest["model_id"] == MODEL_ID and manifest["model_revision"] == MODEL_REVISION
    assert manifest["dimensions"] == 1024
    assert manifest["corpus_sha256"] == sha(chunks)
    assert manifest["artifacts"]["index.faiss"]["sha256"] == sha(index_dir / "index.faiss")
    assert manifest["validation"]["self_match_passed"] is True
    subprocess.run([sys.executable, "-m", "retrieval_runtime.evaluate",
                    "--index", str(index_dir), "--model-path", str(args.model_path.resolve()),
                    "--intents", str(INTENTS), "--output", str(work / "retrieval-evaluation.json")],
                   cwd=REPO, check=True)
    evaluation = json.loads((work / "retrieval-evaluation.json").read_text())
    assert evaluation["all_passed"] is True
    result.update({"vector_build_verified": True, "new_index_sha256": sha(index_dir / "index.faiss"),
                   "retrieval_evaluation_passed": evaluation["passed"],
                   "retrieval_evaluation_total": evaluation["total"],
                   "publication_status": "not_published", "live_deployment": False})
    write(work / "voice-preflight.json", result)
    print("Candidate index verified locally; no publication or live deployment performed.")


if __name__ == "__main__":
    main()
