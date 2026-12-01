"""Boundary tests use only synthetic LINE events and injected fake transports."""

import base64
import hashlib
import hmac
import json
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient

from line_adapter.app import Settings, build_reply, create_app, valid_signature


SECRET = "synthetic-local-test-secret"
HIT = {
    "id": "fixture-self-application",
    "text": "這是離線測試用的官網內容樣本。正式回覆必須使用已驗證的索引內容。",
    "source_url": "https://yesvisa.org/taiwan-compatriot-permit/self-application/",
    "score": 0.8,
    "answer_eligible": True,
}


class FakeSender:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    async def reply(self, token, text):
        self.calls.append((token, text))
        if self.fail:
            raise TimeoutError("Simulated uncertain delivery")
        return "sent"


class WebhookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sender = FakeSender()
        self.search_count = 0

    def tearDown(self):
        self.tmp.cleanup()

    def client(self, live=False, search=None, sender=None, destination=""):
        def fixture_search(query, top_k=3):
            self.search_count += 1
            return [HIT]
        settings = Settings(
            channel_secret=SECRET,
            channel_access_token="synthetic-token" if live else "",
            database_path=str(Path(self.tmp.name) / "events.sqlite3"),
            live=live,
            destination=destination,
        )
        return TestClient(create_app(settings, search=search or fixture_search, sender=sender or self.sender))

    def envelope(self, event_id="event-1", query="台胞證自己辦", **event_fields):
        event = {
            "type": "message", "webhookEventId": event_id,
            "replyToken": "synthetic-reply-token", "mode": "active",
            "source": {"type": "user", "userId": "synthetic-user"},
            "message": {"type": "text", "text": query},
            **event_fields,
        }
        return {"destination": "synthetic-bot", "events": [event]}

    def send(self, client, payload, tamper=False):
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
        signature = base64.b64encode(hmac.new(SECRET.encode(), raw, hashlib.sha256).digest()).decode()
        if tamper:
            raw += b" "
        return client.post("/line/webhook", content=raw, headers={"x-line-signature": signature})

    def test_changed_body_rejected_before_search_or_send(self):
        response = self.send(self.client(live=True), self.envelope(), tamper=True)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.search_count, 0)
        self.assertEqual(self.sender.calls, [])

    def test_signed_empty_events_verifies_url(self):
        response = self.send(self.client(), {"destination": "synthetic-bot", "events": []})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["results"], [])

    def test_dry_run_quotes_source_without_network(self):
        response = self.send(self.client(), self.envelope())
        self.assertEqual(response.status_code, 200)
        result = response.json()["results"][0]
        self.assertEqual(result["state"], "dry_run")
        self.assertIn(HIT["source_url"], result["text"])
        self.assertIn(HIT["text"], result["text"])
        self.assertEqual(self.sender.calls, [])

    def test_duplicate_across_restart_replies_once(self):
        first = self.send(self.client(live=True), self.envelope())
        second = self.send(self.client(live=True), self.envelope(deliveryContext={"isRedelivery": True}))
        self.assertEqual(first.json()["results"][0]["state"], "sent")
        self.assertEqual(second.json()["results"][0]["state"], "duplicate")
        self.assertEqual(len(self.sender.calls), 1)

    def test_uncertain_delivery_is_not_sent_again(self):
        sender = FakeSender(fail=True)
        client = self.client(live=True, sender=sender)
        first = self.send(client, self.envelope())
        second = self.send(client, self.envelope())
        self.assertEqual(first.json()["results"][0]["state"], "delivery_unknown")
        self.assertEqual(second.json()["results"][0]["state"], "duplicate")
        self.assertEqual(len(sender.calls), 1)

    def test_retrieval_failure_can_retry_without_false_success(self):
        calls = []
        def sometimes(query, top_k=3):
            calls.append(query)
            if len(calls) == 1:
                raise ConnectionError("Synthetic backend failure")
            return [HIT]
        client = self.client(search=sometimes)
        self.assertEqual(self.send(client, self.envelope()).status_code, 503)
        response = self.send(client, self.envelope())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["results"][0]["state"], "dry_run")

    def test_standby_group_and_non_text_are_not_answered(self):
        client = self.client(live=True)
        payloads = [
            self.envelope(mode="standby"),
            self.envelope(source={"type": "group", "groupId": "synthetic-group"}),
            self.envelope(message={"type": "image", "id": "synthetic-image"}),
        ]
        for payload in payloads:
            self.assertEqual(self.send(client, payload).json()["results"], [])
        self.assertEqual(self.sender.calls, [])
        self.assertEqual(self.search_count, 0)

    def test_destination_must_match_if_configured(self):
        response = self.send(self.client(destination="different-bot"), self.envelope())
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.search_count, 0)

    def test_personal_case_requires_human_and_no_false_transfer(self):
        response = self.send(self.client(), self.envelope(query="查詢我的案件進度"))
        result = response.json()["results"][0]
        self.assertEqual(result["kind"], "human_required")
        self.assertIn("不代表案件已受理或已轉接", result["text"])
        self.assertEqual(self.search_count, 0)

    def test_friday_next_day_conflict_requires_human(self):
        for query in ["週五辦24小時急件", "星期五送件星期六取件", "周五辦一天急件"]:
            result = build_reply(query, [HIT])
            self.assertEqual(result["kind"], "human_required")

    def test_unverified_or_external_text_cannot_be_answer(self):
        bad_hits = [
            {**HIT, "answer_eligible": False},
            {**HIT, "source_url": "https://yesvisa.org.attacker.invalid/"},
            {**HIT, "source_url": "https://yesvisa.org:bad/"},
        ]
        result = build_reply("一般問題", bad_hits)
        self.assertEqual(result["kind"], "insufficient_evidence")

    def test_planned_branch_not_routed_for_current_visit(self):
        hit = {**HIT, "operating_status": "planned"}
        self.assertEqual(build_reply("今天去哪裡辦", [hit])["kind"], "insufficient_evidence")
        self.assertEqual(build_reply("新埔店何時開幕", [hit])["kind"], "source_excerpt")

    def test_live_mode_fails_closed_without_credentials(self):
        with self.assertRaises(RuntimeError):
            create_app(Settings(live=True))


if __name__ == "__main__":
    unittest.main()
