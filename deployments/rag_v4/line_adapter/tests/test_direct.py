from dataclasses import replace
from pathlib import Path
import unittest
from fastapi.testclient import TestClient
import test_webhook as base
from line_adapter.app import Settings, create_app
try:
    from yesvisa_line_guidance import guidance, DATES, DOCS, DATE_ACTION
except ImportError:
    from line_adapter.yesvisa_line_guidance import guidance, DATES, DOCS, DATE_ACTION


class QuickReplySender(base.FakeSender):
    def __init__(self):
        super().__init__()
        self.messages = []

    async def reply_message(self, token, message):
        self.messages.append(message)
        return await self.reply(token, message["text"])


class DirectTests(unittest.TestCase):
    def setUp(self):
        self.fixture = base.WebhookTests()
        self.fixture.setUp()
        self.fixture.sender = QuickReplySender()
        self.addCleanup(self.fixture.tearDown)
        self.s = Settings(channel_secret=base.SECRET, channel_id="001",live=True,
                          pilot_code="private-invite",direct_customers=True,
                          database_path=str(Path(self.fixture.tmp.name)/"direct.db"))
        self.client=TestClient(create_app(self.s,lambda q,top_k: [base.HIT],self.fixture.sender))
        self.seq = 0

    def ask(self, text, user="public", message=None):
        self.seq += 1
        env=self.fixture.envelope(query=text,webhookEventId=str(self.seq),source={"type":"user","userId":user})
        if message:
            env["events"][0]["message"]=message
        result=self.fixture.send(self.client,env).json()["results"][0]["state"]
        return result,self.fixture.sender.calls[-1][1] if result=="sent" else ""

    def actions(self):
        return [item["action"] for item in self.fixture.sender.messages[-1]["quickReply"]["items"]]

    def postback(self, data=DATE_ACTION, selected="2027-01-08", **extra):
        self.seq += 1
        env = self.fixture.envelope(webhookEventId=str(self.seq),type="postback",
                                    source={"type":"user","userId":"public"},
                                    postback={"data":data,"params":{"date":selected}}, **extra)
        env["events"][0].pop("message", None)
        return self.fixture.send(self.client,env).json()["results"]

    def test_picker_selection_city_branch_and_map(self):
        self.ask("我要辦台胞證")
        options = self.actions()
        self.assertEqual([o["label"] for o in options],["選出國日期","日期還沒定","找門市","客服人員"])
        self.assertEqual(options[0]["type"],"datetimepicker")
        self.assertEqual(options[0]["mode"],"date")
        self.assertEqual(self.postback(options[0]["data"]),[{"state":"sent"}])
        self.assertIn("2027-01-08",self.fixture.sender.calls[-1][1])
        self.assertEqual([o["label"] for o in self.actions()],["台北","桃園","台中","客服人員"])
        for city, count in [("台北",2),("桃園",3),("台中",2)]:
            self.ask(city)
            stores = self.actions()[:-1]
            self.assertEqual(len(stores),count)
            for store in stores:
                _, body = self.ask(store["text"])
                self.assertIn("營業時間和地圖",body)
                self.assertEqual(self.actions()[0]["type"],"uri")
                self.assertIn(self.actions()[0]["uri"],body)

    def test_undecided_or_skip_date_and_handoff(self):
        for option in ["日期還沒定","找門市"]:
            self.ask("辦台胞證")
            self.ask(option)
            self.assertEqual(self.actions()[0]["label"],"台北" if option=="日期還沒定" else "台北中山店")
        n=len(self.fixture.sender.messages)
        self.assertIn("客服人員",self.ask(self.actions()[-1]["text"])[1])
        self.assertEqual(self.postback(),[{"state":"human_chat"}])
        self.assertEqual(len(self.fixture.sender.messages),n)

    def test_unknown_invalid_and_standby_postbacks_are_silent(self):
        self.assertEqual(self.postback("unrelated"),[])
        self.assertEqual(self.postback(selected="2027-02-30"),[])
        self.assertEqual(self.postback(mode="standby"),[])
        self.assertEqual(self.fixture.sender.calls,[])

    def test_reservations_hours_and_store_selection(self):
        for text in ("要預約嗎？","需要預約嗎","我想預約","線上預約","預約","台胞證要先預約嗎","營業時間"):
            _, body = self.ask(text)
            self.assertIn("不用預約",body)
            self.assertIn("台北中山店　10:00–19:30",body)
            self.assertIn("台北松江南京店　09:00–18:30",body)
            self.assertIn("台中台灣大道店　09:00–18:00",body)
            self.assertIn("您想去哪一間門市辦理",body)
            self.assertEqual(len(self.actions()),8)
        self.assertIn("5 號出口", self.ask("中山店")[1])
        self.ask("營業時間")
        self.assertIn("週日公休",self.ask("南崁店")[1])
        self.assertIn("同事",self.ask("我想取消預約")[1])
        self.assertEqual(self.ask("營業時間")[0],"human_chat")

    def test_sunday_visit_with_two_parallel_travelers(self):
        a, b = "taipei_guest", "zhongli_guest"
        self.ask("請問要預約嗎？",a)
        self.assertEqual(len(self.actions()),8)
        self.ask("週日有開嗎？",b)
        self.assertEqual([item["label"] for item in self.actions()],
                         ["台北中山店","台北松江南京店","桃園站前店","台中文心崇德店","客服人員"])
        self.assertIn("11:00–16:00",self.ask("桃園",b)[1])
        self.assertEqual([item["label"] for item in self.actions()],["桃園站前店","客服人員"])
        msg=self.ask("那中壢呢？",b)[1]
        self.assertTrue(msg.startswith("中壢站前店週日公休"))
        self.assertIn("桃園站前店",msg)
        self.assertEqual(self.actions()[0]["uri"],"https://yesvisa.org/chain-store/taoyuan/")
        self.ask("客服人員",b)
        self.assertEqual(self.ask("我下午到",b)[0],"human_chat")
        self.assertIn("4 號出口",self.ask("台北松江南京店",a)[1])
        self.assertIn("已恢復",self.ask("恢復AI客服",b)[1])

    def test_sunday_in_same_question_and_change_of_visit_day(self):
        self.assertTrue(self.ask("南崁店禮拜天有開嗎？")[1].startswith("南崁店週日公休"))
        self.assertIn("週六 11:00–16:00",self.ask("改星期六去南崁店")[1])
        self.assertTrue(self.ask("我想週日去中壢")[1].startswith("中壢站前店週日公休"))
        self.assertTrue(self.ask("台灣大道週日有開嗎")[1].startswith("台中台灣大道店週日公休"))

    def test_customer_flow(self):
        st,reply=self.ask("我要辦台胞證")
        self.assertEqual(st,"sent")
        self.assertLess(reply.index("護照正本"),reply.index("7 間"))
        self.assertIn("最快幾號出國",reply)
        self.assertNotIn("草稿",reply)
        self.assertTrue(self.client.app.state.customer_reply_accepted)
        self.assertIn("靠近哪個",self.ask("12/12 上午八點")[1])
        reply=self.ask("我在行天宮")[1]
        self.assertIn("松江南京",reply)
        self.assertIn("4 號出口",reply)

    def test_urgent_dates_and_given_flight(self):
        r=self.ask("台胞證急件，12/12 就要飛")[1]
        self.assertIn(DATES,r)
        self.assertNotIn("最快幾號出國",r)
        self.assertIn("哪個捷運站",r)
        r=self.ask("中壢火車站")[1]
        self.assertIn("週日公休",r)
        self.assertIn("桃園站前",r)

    def test_private_staff_and_native_keywords(self):
        self.assertEqual(self.ask("查件進度")[0],"silent")
        self.assertEqual(self.ask("繼續")[0],"human_chat")
        self.assertIn("恢復",self.ask("恢復AI客服")[1])
        self.assertIn("您想去哪一間",self.ask("營業時間")[1])
        self.ask("private-invite","staff")
        self.assertIn("給同事的草稿",self.ask("擬稿 護照查驗","staff")[1])
        self.assertIn("很簡單",self.ask("辦台胞證","staff")[1])

    def test_attachments_and_special_cases(self):
        self.assertEqual(self.ask("",message={"type":"image","id":"fake"})[0],"sent")
        self.assertEqual(self.ask("我補件了")[0],"human_chat")
        self.assertIn(DOCS,self.ask("孩子未滿14歲辦台胞證","other")[1])
        self.assertIn("來源",self.ask("越南簽證多久","new")[1])

    def test_specific_permit_questions_reach_v4(self):
        for q in ["台胞證照片規定","台胞證跨區取件","台胞證為什麼要查護照晶片","台胞證效期多久","台胞證可以自己辦嗎"]:
            self.assertIn(base.HIT["source_url"],self.ask(q)[1])
        self.assertIn("很簡單",self.ask("我想辦理台胞證")[1])

    def test_staff_template_age_and_walk_in_language(self):
        self.assertIn("身分證", self.ask("台灣出生，14歲的小孩想辦台胞證")[1])
        self.assertIn("法定代理人", self.ask("台灣出生，14歲的小孩想辦台胞證")[1])
        self.assertIn("戶口名簿", self.ask("台灣出生的7歲小孩辦台胞證")[1])
        self.assertNotIn("詳細記事版戶口名簿", self.ask("7歲，非台灣出生辦台胞證")[1])
        self.assertIn("免預約",self.ask("台灣出生30歲第一次辦台胞證","b")[1])
        self.assertIn("所在地",self.ask("人在大陸，台胞證遺失了","c")[1])

    def test_store_routes_and_topic_change(self):
        for q,slug in [("雙連","zhongshan"),("行天宮","songjiangnanjing"),("桃園站前","taoyuan"),
                       ("內壢","zhongli"),("南崁","nankan"),("台灣大道","taichung"),("北屯","wenxin-chongde-store")]:
            self.assertIn("/"+slug+"/",guidance(q,"location")[0])
        self.assertNotIn("捷運到南崁",guidance("南崁","location")[0])
        self.assertIsNone(guidance("我要辦越南電子簽證","location")[0])
        self.assertIn("縣市",guidance("美麗島站","location")[0])
        self.assertIn("遺失表單",guidance("台胞證遺失怎麼辦","")[0])
