"""Validate Gradio 6.31 UI/API/MCP and LINE coexistence without real messaging."""
import argparse
import base64
import datetime as dt
import hashlib
import hmac
import json
from pathlib import Path
import tempfile

import gradio as gr
from fastapi.testclient import TestClient

from line_adapter.app import Settings
from line_adapter.space_mount import build_space_app


def legacy_lookup(question: str) -> str:
    """Read-only legacy test lookup.

    Args:
        question: Synthetic test question.
    Returns:
        Synthetic response.
    """
    return "legacy:" + question


def rag_lookup(question: str) -> dict:
    """Read-only test vector lookup.

    Args:
        question: Synthetic test question.
    Returns:
        Synthetic retrieval result; no vectors are claimed by this fixture.
    """
    return {"fixture": True, "question": question}


def demo_fixture():
    with gr.Blocks(title="Offline mount validation") as demo:
        query = gr.Textbox()
        response = gr.Textbox()
        gr.Button("Legacy").click(legacy_lookup, query, response, api_name="legacy_lookup")
        vector_response = gr.JSON()
        gr.Button("RAG").click(rag_lookup, query, vector_response, api_name="rag_v4_search")
    return demo


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    checks = {}
    with tempfile.TemporaryDirectory() as tmp:
        secret = "synthetic-mount-test-secret"
        settings = Settings(channel_secret=secret, database_path=str(Path(tmp) / "events.sqlite3"))
        app = build_space_app(
            demo_fixture(), settings=settings, retrieval_search=lambda query, top_k=3: [],
            retrieval_status=lambda: {"status": "fixture", "ready": True},
        )
        with TestClient(app) as client:
            checks["gradio_root_ui"] = client.get("/").status_code == 200
            config = client.get("/config")
            checks["gradio_config"] = config.status_code == 200
            api = client.get("/gradio_api/info")
            api_text = api.text
            checks["legacy_and_new_api_names_preserved"] = api.status_code == 200 and "/legacy_lookup" in api_text and "/rag_v4_search" in api_text
            schema = client.get("/gradio_api/mcp/schema")
            checks["mcp_schema_preserved"] = schema.status_code == 200 and "legacy_lookup" in schema.text and "rag_v4_search" in schema.text
            called = client.post("/gradio_api/call/legacy_lookup", json={"data": ["offline"]})
            if called.status_code == 200 and called.json().get("event_id"):
                response = client.get("/gradio_api/call/legacy_lookup/" + called.json()["event_id"])
                checks["legacy_queue_call_executes"] = response.status_code == 200 and "legacy:offline" in response.text
            else:
                checks["legacy_queue_call_executes"] = False
            status = client.get("/line/status")
            checks["line_status_registered_before_root_mount"] = status.status_code == 200 and status.json()["live_enabled"] is False
            raw = b'{"destination":"synthetic-bot","events":[]}'
            signature = base64.b64encode(hmac.new(secret.encode(), raw, hashlib.sha256).digest()).decode()
            verification = client.post("/line/webhook", content=raw, headers={"x-line-signature": signature})
            checks["signed_line_verification_200"] = verification.status_code == 200
            invalid = client.post("/line/webhook", content=raw)
            checks["unsigned_line_request_401"] = invalid.status_code == 401
        missing = build_space_app(
            demo_fixture(), settings=Settings(database_path=str(Path(tmp) / "missing.sqlite3")),
            retrieval_search=lambda query, top_k=3: [], retrieval_status=lambda: {"status": "fixture", "ready": True},
        )
        with TestClient(missing) as client:
            checks["missing_secret_webhook_503"] = client.post("/line/webhook", content=raw).status_code == 503
            checks["missing_secret_keeps_gradio_available"] = client.get("/config").status_code == 200
    result = {
        "evaluated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "gradio_version": gr.__version__,
        "scope": "Local Gradio mount, legacy API queue, MCP schema, and signed synthetic LINE webhooks",
        "checks": checks,
        "passed": sum(checks.values()), "total": len(checks), "all_passed": all(checks.values()),
        "real_customer_messages_sent": 0, "line_platform_connected": False,
    }
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(0 if result["all_passed"] else 1)


if __name__ == "__main__":
    main()
