import asyncio
import time
import unittest
from dataclasses import replace
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
import test_webhook as base
from line_adapter.app import create_app, Settings, LineSender


class CutoverTests(unittest.TestCase):
    def setUp(self):
        self.fixture = base.WebhookTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.settings = Settings(channel_secret=base.SECRET, channel_id="001", live=True,
                                 database_path=str(Path(self.fixture.tmp.name) / "case.sqlite3"), pilot_code="test-secret")
        self.new_client()

    def new_client(self):
        self.client = TestClient(create_app(self.settings, lambda q, top_k: [base.HIT], self.fixture.sender))

    def issue(self, number, question, user="staff"):
        env = self.fixture.envelope(query=question, webhookEventId=str(number), source={"type":"user","userId":user})
        return self.fixture.send(self.client,env).json()["results"]

    def test_pilot_only_real_reply_and_enrollment(self):
        self.assertEqual(self.issue(1,"請問門市地址","customer"), [])
        self.assertFalse(self.client.app.state.pilot_reply_accepted)
        self.assertEqual(self.issue(2,"test-secret"), [{"state":"sent"}])
        self.assertTrue(self.client.app.state.pilot_reply_accepted)
        self.assertIn(base.HIT["source_url"], self.fixture.sender.calls[-1][1])
        self.assertEqual(self.issue(3,"test-secret","second"), [])
        self.assertEqual(self.issue(4,"請問費用","second"), [])
        self.assertEqual(len(self.fixture.sender.calls),1)

    def test_human_pause_resume_isolation_and_reopen(self):
        self.issue(1,"test-secret")
        self.issue(2,"真人客服")
        self.new_client()
        self.assertEqual(self.issue(3,"我已補資料"),[{"state":"human_chat"}])
        self.assertEqual(len(self.fixture.sender.calls),2)
        self.assertEqual(self.issue(4,"恢復AI客服"),[{"state":"sent"}])
        self.assertEqual(self.issue(5,"台胞證文件"),[{"state":"sent"}])
        self.assertEqual(self.issue(6,"文件","customer"),[])

    def test_no_live_with_only_channel_id(self):
        with self.assertRaises(RuntimeError):
            create_app(replace(self.settings,channel_secret=""))

    def test_two_staff_can_edit_independently_and_customer_is_silent(self):
        self.settings = replace(self.settings,staff_assist=True)
        self.new_client()
        for i, worker in enumerate(("colleague_a","colleague_b")):
            self.assertEqual(self.issue(10+i,"test-secret",worker),[{"state":"sent"}])
            self.assertIn("給同事的草稿",self.fixture.sender.calls[-1][1])
        self.assertEqual(self.issue(12,"台胞證文件","customer"),[])
        self.assertEqual(self.issue(13,"明早要飛，急件可以嗎？","colleague_b"),[{"state":"sent"}])
        self.assertIn("當天的收件情況",self.fixture.sender.calls[-1][1])
        self.assertEqual(self.issue(14,"門市地址","colleague_b"),[{"state":"sent"}])
        self.assertIn(base.HIT["source_url"],self.fixture.sender.calls[-1][1])

    def test_missing_staff_invite_never_enables_customer_replies(self):
        self.settings = replace(self.settings,staff_assist=True,pilot_code="")
        self.new_client()
        self.assertEqual(self.issue(1,"台胞證文件","customer"),[])
        self.assertEqual(self.fixture.sender.calls,[])

class IssuanceTests(unittest.IsolatedAsyncioTestCase):
    async def test_renew_and_legacy(self):
        calls = []
        def transport(req):
            self.assertEqual(str(req.url),"https://api.line.me/oauth2/v3/token")
            self.assertIn(b"grant_type=client_credentials",req.content)
            calls.append(req)
            return httpx.Response(200,json={"access_token":"unit"+str(len(calls)),"expires_in":900})
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            sender=LineSender("","testid","testsecret")
            a,b=await asyncio.gather(sender.auth_headers(client),sender.auth_headers(client))
            self.assertEqual(a,b)
            self.assertEqual(len(calls),1)
            sender.refresh_at=time.monotonic()-1
            self.assertNotEqual(await sender.auth_headers(client),a)
            self.assertEqual(await LineSender("fixed").auth_headers(client),{"Authorization":"Bearer fixed"})
            self.assertEqual(len(calls),2)
