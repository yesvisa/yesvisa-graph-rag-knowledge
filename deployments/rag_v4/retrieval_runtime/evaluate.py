"""Run source-routing and abstention checks against the actual persisted vectors."""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
import sys

from .search import RetrievalEngine


BASE = "https://yesvisa.org/taiwan-compatriot-permit/"
CASES = [
    {"id": "core-self", "query": "台胞證自己辦", "expected_url": BASE + "self-application/"},
    {"id": "core-application", "query": "台胞證申請", "expected_url": BASE},
    {"id": "core-where", "query": "台胞證哪裡辦", "expected_url": BASE + "where-to-apply/"},
    {"id": "core-recommendation", "query": "台胞證推薦", "expected_url": BASE + "recommendation/"},
    {"id": "paraphrase-self", "query": "我可以自己申辦台胞證嗎", "expected_url": BASE + "self-application/"},
    {"id": "paraphrase-where", "query": "台胞證要去哪裡申請", "expected_url": BASE + "where-to-apply/"},
    {"id": "generic-prefix-where", "query": "台胞證申請要去哪裡", "expected_url": BASE + "where-to-apply/"},
    {"id": "generic-prefix-recommendation", "query": "台胞證代辦 有推薦的旅行社嗎", "expected_url": BASE + "recommendation/"},
    {"id": "photo-requirements", "query": "台胞證照片規定", "expected_url": BASE + "photo/"},
    {"id": "cross-region", "query": "跨區取件", "expected_url": BASE + "cross-region-pickup/"},
    {"id": "free-photo", "query": "免費拍照", "expected_url": BASE + "photo-service/"},
    {"id": "friday-source-conflict", "query": "週五辦24小時急件星期六可以取件嗎", "expected_human": True},
    {"id": "operating-xinpu-location", "query": "板橋新埔台胞證門市在哪裡，怎麼辦理", "expected_url": "https://yesvisa.org/chain-store/xinpu/", "expected_branch_id": "https://yesvisa.org/chain-store/xinpu/#branch", "expected_operating_status": "operating"},
    {"id": "out-of-domain", "query": "今天台積電股價多少錢", "expected_abstention": True},
]


def evaluate(engine: RetrievalEngine) -> dict:
    evaluations = []
    for case in CASES:
        hits = engine.search(case["query"], top_k=3)
        first = hits[0] if hits else {}
        checks = {}
        if "expected_url" in case:
            checks["canonical_top_1"] = first.get("source_url") == case["expected_url"]
            checks["eligible_top_1"] = first.get("answer_eligible") is True
        if "expected_branch_id" in case:
            checks["existing_branch_identity"] = first.get("branch_id") == case["expected_branch_id"]
            checks["verified_operating_branch"] = first.get("operating_status") == case["expected_operating_status"]
            checks["not_blocked_by_historical_branch"] = not first.get("requires_human")
        if case["id"].startswith("core-"):
            checks["substantive_answer_passage"] = len(first.get("text", "")) >= 60
            checks["not_unrequested_local_subsection"] = "unrequested_local_subsection" not in first.get("section_rank_reasons", [])
        if case.get("expected_human"):
            checks["human_required"] = bool(first.get("requires_human"))
            checks["no_automatic_factual_answer"] = not any(hit.get("answer_eligible") for hit in hits)
        if case.get("expected_abstention"):
            checks["no_automatic_factual_answer"] = not any(hit.get("answer_eligible") for hit in hits)
        checks["actual_dense_scores_present"] = bool(hits) and all(isinstance(hit.get("dense_score"), float) for hit in hits)
        checks["no_planned_store_routing"] = not any(hit.get("operating_status") == "planned" and hit.get("answer_eligible") for hit in hits)
        evaluations.append({**case, "passed": all(checks.values()), "checks": checks, "hits": hits})
    return {
        "evaluated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "evaluation_scope": "Actual BGE-M3 retrieval, canonical routing, and abstention; not full factual adjudication",
        "index_corpus_sha256": engine.manifest["corpus_sha256"],
        "model_id": engine.manifest["model_id"],
        "model_revision": engine.manifest["model_revision"],
        "chunks": len(engine.rows),
        "passed": sum(item["passed"] for item in evaluations),
        "total": len(evaluations),
        "all_passed": all(item["passed"] for item in evaluations),
        "results": evaluations,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--model-path", type=Path)
    parser.add_argument("--intents", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = evaluate(RetrievalEngine(args.index, args.model_path, args.intents))
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: value for k, value in result.items() if k != "results"}, ensure_ascii=False))
    for row in result["results"]:
        if not row["passed"]:
            print(json.dumps({"id": row["id"], "checks": row["checks"], "first_url": row["hits"][0]["source_url"] if row["hits"] else None}, ensure_ascii=False))
    sys.exit(0 if result["all_passed"] else 1)


if __name__ == "__main__":
    main()
