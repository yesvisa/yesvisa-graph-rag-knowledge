"""Exercise signed synthetic LINE requests against the real BGE-M3 index.

No customer messages are sent; the sender raises if the application tries to use
the network messaging path. This is not a LINE platform connectivity check.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import hmac
import json
from pathlib import Path
import tempfile

from fastapi.testclient import TestClient

from line_adapter.app import Settings, create_app
from retrieval_runtime.search import RetrievalEngine


class NoNetworkSender:
    async def reply(self, token, text):
        raise AssertionError("Offline integration check must never send a LINE reply")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--model-path", type=Path)
    parser.add_argument("--intents", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    engine = RetrievalEngine(args.index, args.model_path, args.intents)
    secret = "synthetic-offline-integration-secret"
    cases = [
        ("台胞證自己辦", "source_excerpt", "self-application/"),
        ("台胞證申請", "source_excerpt", "https://yesvisa.org/taiwan-compatriot-permit/"),
        ("台胞證哪裡辦", "source_excerpt", "where-to-apply/"),
        ("台胞證推薦", "source_excerpt", "recommendation/"),
        ("週五辦24小時急件星期六能取件嗎", "human_required", None),
        ("今天台積電股價多少錢", "insufficient_evidence", None),
    ]
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(channel_secret=secret, live=False, database_path=str(Path(tmp) / "events.sqlite3"))
        client = TestClient(create_app(settings, search=engine.search, sender=NoNetworkSender()))
        for i, (query, expected_kind, expected_url) in enumerate(cases):
            payload = {"destination": "synthetic-test-bot", "events": [{
                "type": "message", "mode": "active", "webhookEventId": f"offline-case-{i}",
                "replyToken": "synthetic-reply-token", "source": {"type": "user", "userId": "synthetic-user"},
                "message": {"type": "text", "text": query},
            }]}
            raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            signature = base64.b64encode(hmac.new(secret.encode(), raw, hashlib.sha256).digest()).decode("ascii")
            response = client.post("/line/webhook", content=raw, headers={"x-line-signature": signature})
            answer = response.json().get("results", [{}])[0]
            passed = response.status_code == 200 and answer.get("kind") == expected_kind and answer.get("state") == "dry_run"
            if expected_url:
                passed = passed and expected_url in answer.get("text", "")
            results.append({"query": query, "expected_kind": expected_kind, "expected_url": expected_url, "status": response.status_code, "passed": passed, "answer": answer})
    report = {
        "evaluated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "mode": "signed_synthetic_webhook_with_real_bge_m3_index",
        "model_revision": engine.manifest["model_revision"],
        "corpus_sha256": engine.manifest["corpus_sha256"],
        "live_connected": False, "real_line_api_called": False, "real_customer_messages_sent": 0,
        "passed": sum(item["passed"] for item in results), "total": len(results),
        "all_passed": all(item["passed"] for item in results), "results": results,
    }
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "results"}, ensure_ascii=False))
    raise SystemExit(0 if report["all_passed"] else 1)


if __name__ == "__main__":
    main()
