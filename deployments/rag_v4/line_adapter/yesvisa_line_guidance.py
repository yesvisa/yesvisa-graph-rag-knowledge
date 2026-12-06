"""Customer-facing Taiwan permit guidance using the official store and document lists."""
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

DIRECTORY = "https://yesvisa.org/chain-store/"
DATES = "https://yesvisa.org/taiwan-compatriot-permit/urgent/#yv-urgent-date-board"
DOCS = "https://yesvisa.org/taiwan-compatriot-permit/documents/"
PRICE = "https://yesvisa.org/taiwan-compatriot-permit/price/"
NETWORK = "台北、桃園、台中都有我們的直營門市，一共 7 間。一般到店辦理免預約，選您順路的那間就好。"
LOCATION = "您靠近哪個捷運站、火車站或哪一區？我幫您指路。"
DEPART = "您最快幾號出國？大概日期就可以。有訂機票的話，也可以告訴我起飛時間。"
BASE = "辦理台胞證很簡單！台灣出生的一般成人，帶有效晶片護照正本、身分證正本就好。"
PHOTO = "符合方案可在門市免費拍照。"
DATE_INFO = "急件預估取件日可看這裡，實際時間由門市確認。\n" + DATES
URGENT = re.compile(r"加急|急件|特急|最快|很趕|趕得[上及]|多久|幾天|何時.{0,4}(拿|取|出國)|什麼時候.{0,4}(拿|取)|取件日|幾號.{0,4}(取|拿)|什麼時候會好|12\s*(?:h|小時)|24\s*(?:h|小時)",re.I)
SPECIAL = re.compile(r"未成年|未滿|小孩|小朋友|孩子|兒童|寶寶|幼兒|非台灣出生|(?:國外|外國|大陸|中國|香港|港澳|澳門|美國|越南|日本)出生|改[過]?名|雙胞胎|護照.{0,3}(過期|失效)")
TRAVEL_DATE = re.compile(r"\d{1,2}\s*(?:[/月.-]\s*\d{1,2}|[號日])|明早|明[天晚晨]|後天|[下本這](?:個)?(?:週|周|星期|禮拜)|(?:星期|週|周|禮拜)[一二三四五六日天]|尚未決定|還沒[訂定決]|不確定|未確定|還不確定")
PERMIT = re.compile(r"台胞[証證]|台包證|首辦|第一次辦|新辦|換[領發]|續[辦期]|補[發辦]|舊證|辦證|辦理文件|準備.{0,4}(資料|文件)|要帶什麼|要準備什麼|^(文件|資料|辦理|需要什麼)$")
OTHER = re.compile(r"越南|越簽|泰簽|泰國|美簽|澳簽|台灣護照|辦護照|護照換發|換護照|護照代辦|港簽|網卡")
NATIVE = set("""查件進度 我要辦護照! 各國簽證辦理! 網卡資訊 網卡 時間與地點! 護照委任書 聯繫客服! 聯繫客服 人不在台灣 我要辦護照 位置 地點 在哪裡 地址 幾號出口 捷運站 電話 聯絡 在哪 那哪 你們在哪裡 請問你們在哪裡 你們在哪個捷運站 地址為何呢 地址為何 靠近哪裡 國外出生 5 美國出生""".split())
BRANCHES = {
    "中山": ("zhongshan","台北中山店","到捷運中山站，5 號出口左轉就是中山京鑽大樓。搭電梯到 4 樓 3 室（南京西路 41 號）。"),
    "松江": ("songjiangnanjing","台北松江南京店","到捷運松江南京站，4 號出口直走約 50 公尺，到大華大樓 4 樓 C 室（松江路 75-1 號）。"),
    "桃園": ("taoyuan","桃園站前店","搭台鐵到桃園站，步行到復興路 186 號，進水利會大樓搭電梯到 12 樓。"),
    "中壢": ("zhongli","中壢站前店","搭台鐵到中壢站，步行到中山路 88 號，進勝利天廈搭電梯到 13 樓之 5。"),
    "南崁": ("nankan","南崁店","門市在台茂附近，南崁路一段 83 號。看到一樓台灣銀行，從環球世貿大樓搭電梯到 11 樓之 8。"),
    "台灣大道": ("taichung","台中台灣大道店","可搭公車到「中正國小（專用道）」站，下車步行約 1 分鐘，到台灣大道與英才路口的企業家大樓 B 棟 9 樓之 3。"),
    "崇德": ("wenxin-chongde-store","台中文心崇德店","搭台中捷運綠線到文心崇德站，步行約 2～3 分鐘。從陶板屋與國泰世華中間進大樓，到 12 樓之 2（崇德路二段 128 號）。"),
}
ORIGINS = [
    (r"台北車站|北車", "中山","從台北車站搭淡水信義線往淡水方向，坐 1 站到中山。"),
    (r"板橋|新埔|海山|江子翠", "中山","可搭板南線到西門，轉松山新店線往松山方向到中山。"),
    (r"西門|北門","中山","可搭松山新店線往松山方向到中山。"),
    (r"中山站|^中山$|雙連|北投|士林|劍潭|圓山|大同區","中山",""),
    (r"忠孝新生|行天宮|頂溪|東門|橘線|中和新蘆線","松江","可搭中和新蘆線到松江南京。"),
    (r"松江|南京復興|台北小巨蛋|南京三民","松江","可搭綠線或橘線到松江南京。"),
    (r"文心|崇德|北屯|潭子|豐原|台中捷運|高鐵台中|台中高鐵|台中市政府站","崇德",""),
    (r"台灣大道|英才路|台中西區|台中火車站|中正國小","台灣大道",""),
    (r"南崁|蘆竹|台茂","南崁",""),
    (r"中壢|內壢|平鎮|楊梅","中壢",""),
    (r"桃園火車站|桃園車站|桃園站前|桃園區|台鐵桃園|八德","桃園",""),
]
CITIES = [("台北|新北","台北有中山、松江南京兩家捷運站旁門市。"),("台中","台中有文心崇德店和台灣大道店。"),("桃園","桃園有桃園站前、中壢站前和南崁三家門市。")]

DATE_ACTION = "yesvisa:permit:departure-date"
REGIONS = {
    "台北": ("中山", "松江"),
    "桃園": ("桃園", "中壢", "南崁"),
    "台中": ("台灣大道", "崇德"),
}
# Standard hours published by the seven operating stores. Holidays use store announcements.
WEEKDAY_HOURS = {
    "中山": "10:00–19:30", "松江": "09:00–18:30",
    "桃園": "10:00–19:00", "中壢": "10:00–18:30", "南崁": "10:00–18:00",
    "台灣大道": "09:00–18:00", "崇德": "10:00–19:00",
}
SUNDAY_CLOSED = {"中壢", "南崁", "台灣大道"}
WEEKEND_HOURS = "11:00–16:00"
HOURS_QUERY = re.compile(r"營業時間|上班時間|開到幾點|幾點.{0,3}(?:開門|關門|營業|打烊|下班)|(?:週末|[週周]六|[週周]日|星期[六日天]|禮拜[六日天]).{0,6}(?:有開|營業|有上班|有辦理|可以辦|能辦|有沒有開)")
def store_hours_text(keys):
    lines = [f"{BRANCHES[key][1]}　{WEEKDAY_HOURS[key]}" for key in keys]
    sunday = "、".join(BRANCHES[key][1] for key in keys if key not in SUNDAY_CLOSED)
    sunday_note = "，其餘公休。" if SUNDAY_CLOSED.intersection(keys) else "。"
    return ("週一至週五\n" + "\n".join(lines) +
            f"\n\n週六　各店 {WEEKEND_HOURS}\n週日　{sunday} {WEEKEND_HOURS}{sunday_note}" +
            "\n國定假日及連假依門市公告。")

def choose_store_reply():
    return ("不用預約，營業時間內直接到門市就可以了！\n\n" +
            store_hours_text(tuple(BRANCHES)) +
            "\n\n您想去哪一間門市辦理？點下方門市，我把地址和交通方式傳給您。",
            "choose_store", False)

SUNDAY = re.compile(r"[週周]日|(?:星期|禮拜)[日天]")
OTHER_VISIT_DAY = re.compile(r"[週周][一二三四五六]|(?:星期|禮拜)[一二三四五六]|平日|工作日|天天|每天")

def sunday_store_menu(region=None):
    keys = REGIONS.get(region, BRANCHES)
    names = "、".join(BRANCHES[key][1] for key in keys if key not in SUNDAY_CLOSED)
    return (f"週日可到{names}辦理，營業時間是 {WEEKEND_HOURS}，一般到店不用預約。"
            "\n國定假日及連假依門市公告。\n\n您想去哪一間門市辦理？",
            "choose_sunday_store", False)

FIND_STORE = "找門市"
DATE_UNDECIDED = "日期還沒定"
PICKED_DATE = "我的出國日期是 "

def departure_from_postback(postback):
    if not isinstance(postback, dict) or postback.get("data") != DATE_ACTION:
        return ""
    params = postback.get("params")
    value = params.get("date") if isinstance(params, dict) else None
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return ""
    try:
        return PICKED_DATE + date.fromisoformat(value).isoformat()
    except ValueError:
        return ""

def message_action(label):
    return {"type": "message", "label": label, "text": label}

def quick_reply_actions(query, text, step, kind):
    """Offer actions that correspond to the next question in the conversation."""
    if kind != "customer_guidance":
        return []
    human = message_action("客服人員")
    maps = [{"type": "uri", "label": name + "地圖", "uri": DIRECTORY + slug + "/"}
            for slug, name, _ in BRANCHES.values() if DIRECTORY + slug + "/" in text]
    if step in {"departure", "departure_known_store"}:
        today = datetime.now(ZoneInfo("Asia/Taipei")).date().isoformat()
        picker = {"type": "datetimepicker", "label": "選出國日期", "data": DATE_ACTION,
                  "mode": "date", "initial": today, "min": today}
        return [picker, message_action(DATE_UNDECIDED), *(maps or [message_action(FIND_STORE)]), human]
    if step == "choose_sunday_store":
        keys = REGIONS.get(query.strip().replace("臺","台"), BRANCHES)
        return [message_action(BRANCHES[key][1]) for key in keys if key not in SUNDAY_CLOSED] + [human]
    if step == "choose_store":
        return [message_action(name) for _, name, _ in BRANCHES.values()] + [human]
    if step == "location":
        region = query.strip().replace("臺","台")
        if region in REGIONS:
            return [message_action(BRANCHES[key][1]) for key in REGIONS[region]] + [human]
        return [message_action(region) for region in REGIONS] + [human]
    return [*maps, human] if maps else []

def line_text_message(text, actions=()):
    message = {"type": "text", "text": text}
    if actions:
        message["quickReply"] = {"items": [{"type": "action", "action": action} for action in actions]}
    return message

def branch_route(q, sunday=False):
    # Exact shop button labels resolve the same way as a typed station name.
    for key, (_, name, _) in BRANCHES.items():
        if q in {name, key + "店"} or (q.startswith(("我想去", "我想在", "我要去")) and name in q):
            q = {"桃園": "桃園站前", "台灣大道": "台灣大道", "中山": "中山站"}.get(key, key)
            break
    for pattern, key, lead in ORIGINS:
        if re.search(pattern,q):
            slug, name, path = BRANCHES[key]
            if sunday and key in SUNDAY_CLOSED:
                alt_slug, alt_name, alt_path = BRANCHES["崇德" if key == "台灣大道" else "桃園"]
                return (f"{name}週日公休。您可以改到{alt_name}，週日 {WEEKEND_HOURS} 營業。"
                        f"\n{alt_path}\n營業時間和地圖：{DIRECTORY}{alt_slug}/")

            weekend = "週六" if key in SUNDAY_CLOSED else "週六、日"
            text = (f"您可以到{name}！{lead}{path}\n平日 {WEEKDAY_HOURS[key]}，{weekend} {WEEKEND_HOURS}。"
                    f"\n營業時間和地圖：{DIRECTORY}{slug}/")
            if key in SUNDAY_CLOSED:
                alt = BRANCHES["崇德" if key == "台灣大道" else "桃園"]
                text += f"\n這間週日公休。週日可選{alt[1]}（通常 11:00～16:00）。\n{DIRECTORY}{alt[0]}/"
            return text
    return ""

def guidance(query, step):
    """Return (text, next step, hold). A None answer falls back to retrieval."""
    q = query.strip().replace("臺","台").replace("！","!")
    now = datetime.now(ZoneInfo("Asia/Taipei"))
    if q in NATIVE or (q in {"有人嗎?","有人嗎？"} and (now.hour,now.minute) <= (5,21)):
        return "",step,q.startswith("聯繫客服") or q=="查件進度"
    sunday_context = step in {"choose_sunday_store", "sunday_route"} and not OTHER_VISIT_DAY.search(q)
    if q == FIND_STORE:
        return sunday_store_menu() if sunday_context else choose_store_reply()
    if q in REGIONS:
        if sunday_context:
            return sunday_store_menu(q)
        return store_hours_text(REGIONS[q])+"\n\n您想去哪一間門市辦理？也可以直接告訴我附近的站名。","location",False
    if q == DATE_UNDECIDED or q.startswith(PICKED_DATE) and re.fullmatch(r"\d{4}-\d{2}-\d{2}",q[len(PICKED_DATE):]):
        if q == DATE_UNDECIDED:
            ack = "沒問題，大概確定行程時再告訴我們就好。"
        else:
            ack = "收到，您的預計出國日是 " + q[len(PICKED_DATE):] + "。"
        if step == "departure_known_store":
            return ack+"帶齊文件到剛才那間門市，就可以請同事確認取件時間。","",False
        return ack+LOCATION,"location",False
    if re.fullmatch(r"(好[的喔哦]?|了解|收到|[謝感]謝[您你]?|OK|謝啦)[!！。～~\s]*",q,re.I):
        return "",step,False
    if re.search(r"人工|真人|客服人員|退款|客訴|投訴|我的.{0,6}進度|案件進度|保證|一定.{0,10}(登機|拿到)|已[經]?送件|我[已經]*付款|這張照片|合格嗎|改.{0,4}取件",q):
        return "請在這裡留言，客服人員會接著為您服務。若有出發期限，也可以留下日期和起飛時間。","",True
    if re.search(r"取消.{0,4}預約|更改.{0,4}預約|預約.{0,6}(?:取消|更改|改期)|查.{0,4}我的預約", q):
        return "請在這裡告訴同事您原本聯繫的門市，讓同事幫您確認。","",True
    store_visit = not OTHER.search(q) or "台胞" in q or "門市" in q
    sunday_visit = SUNDAY.search(q) and not OTHER_VISIT_DAY.search(q) and (
        HOURS_QUERY.search(q) or re.search(r"有沒有開|有開|開嗎|休息|公休|去|到店|想辦|能辦|可以辦|辦理嗎|哪間|哪家|預約",q)
        or q in {"週日", "星期天", "星期日", "禮拜天", "禮拜日"})
    if store_visit and (sunday_context or sunday_visit):
        # A stated flight day is not necessarily the day the traveler visits.
        route = branch_route(q, sunday=True)
        if route and not re.search(r"出國|起飛|出發|班機|要飛|機票|多久|多少錢|文件|準備",q):
            return route, "sunday_route", False
        if (sunday_visit or HOURS_QUERY.search(q)) and not re.search(r"出國|起飛|出發|班機|要飛|機票",q):
            return sunday_store_menu()
    if store_visit and ("預約" in q or HOURS_QUERY.search(q)):
        return choose_store_reply()
    age_match = re.search(r"(?<!\d)(\d{1,2})\s*歲",q)
    age = int(age_match.group(1)) if age_match else None
    unusual = re.search(r"非台灣出生|不是台灣出生|改[過]?名|雙胞胎|監護權|護照.{0,3}(過期|失效)",q)
    if re.search(r"遺失|不見",q) and re.search(r"人在(?:大陸|中國|香港|澳門|國外)|在(?:大陸|中國|香港|澳門|國外).{0,4}(遺失|不見)",q):
        return "您現在在哪個城市？海外遺失要依所在地和返台行程處理，請同事協助確認。","",True
    if age is not None and age < 16 and "台灣出生" in q and not unusual and not OTHER.search(q) and not re.search(r"未滿|不到|以下|以上",q):
        identity = "孩子本人的身分證" if age >= 14 else "孩子的詳細記事版戶口名簿或個人現戶戶籍謄本"
        body = f"台灣出生、{age} 歲辦台胞證，先帶孩子的有效晶片護照、{identity}，還有一位法定代理人的身分證。換發請帶舊台胞證。"+PHOTO
        return body+"\n"+DOCS+"\n\n"+NETWORK+"\n"+DEPART,"departure",False
    personal = SPECIAL.search(q) or (age is not None and age < 18)
    if personal and not (OTHER.search(q) and not re.search("台胞",q)) and not re.search(r"為[什甚]麼|原因",q):
        if age is not None:
            prompt = "請告訴同事申請人的出生地，以及是首辦還是換發。"
        elif re.search("出生",q):
            prompt = "請告訴同事申請人的年齡，以及是首辦還是換發。"
        else:
            prompt = "請告訴同事申請人的年齡、出生地，以及是首辦還是換發。"
        return "我幫您確認這種情況要多帶哪些文件。"+prompt+"\n"+DOCS,"",True
    if OTHER.search(q) and not re.search("台胞",q):
        return None,"",False
    # Detailed factual questions belong to the existing V4 index.
    if re.search(r"為[什甚]麼|為何|原因|效期|有效期限|照片規[定格]|照片尺寸|晶片查驗|護照查驗|免留|留護照|自己辦|跨區取件|一次性|落地簽|拍照規|郵寄|雙重國籍|代[領取]|電話|營業時間|幾點[開關]|有[沒無]有?營業|可以.{0,3}轉機",q):
        return None,"",False
    route_query = q
    if step == "choose_store":
        selection = re.fullmatch(r"(?:我想去|我想在|我要去|想去|我要|我選|想在)?(中山|松江南京|松江|桃園站前|中壢站前|中壢|南崁|台灣大道|文心崇德)(?:店|門市)?(?:辦理|辦)?[。！! ]*",q)
        if selection:
            route_query = selection.group(1)
    route = branch_route(route_query)
    dated = bool(TRAVEL_DATE.search(q))
    urgent = bool(URGENT.search(q) or re.search(r"明早|出國|出發|起飛|班機|來得及",q))
    permit = bool(PERMIT.search(q))
    if re.search(r"多少錢|費用|價[格錢]|收費|報價",q) and (permit or urgent or step):
        prompt = LOCATION if dated else DEPART
        return "台胞證依首辦、換發或遺失，以及您需要的天數計費。這裡可以查對應的價格：\n"+PRICE+"\n"+prompt,"location" if dated else "departure",False
    if not step and not re.search("台胞",q) and re.search(r"越南|護照|港簽|泰國",q) and not PERMIT.search(q):
        return None,"",False
    asks_documents = bool(re.search(r"帶|準備|資料|文件|首辦|第一次|換發|換領|過期|補辦|遺失|不見|找不到|新辦|續辦|如何辦|怎[麼樣]辦",q))
    permit_opening = bool(re.fullmatch(r"(?:您好[，,]?|你好[，,]?|想請問|請問|請問一下|我想要|我想|我要|想要|想|要|請協助|幫我|可以|如何|怎麼)?(?:詢問|問|辦理|辦|申辦|申請|做|代辦)?(?:台胞[證証]|台包證)(?:辦理|代辦|申請|嗎|嘛|喔|呀|呢|謝謝)?[。？！!?～~\s]*",q))
    if (asks_documents or permit_opening or urgent) and not (dated and step and not permit) and not (route and step and not permit and not URGENT.search(q)):
        if re.search("遺失|不見|找不到",q):
            special = "舊台胞證如果遺失，到店再填遺失表單。"
        else:
            special = "" if re.search("首辦|第一次",q) else "換發請把手上的舊台胞證也帶來。"
        body = BASE + special + PHOTO + "\n\n" + NETWORK
        if urgent:
            body += "\n" + DATE_INFO
        if not dated:
            body += "\n\n" + DEPART
        if route:
            body += "\n\n" + route
        elif dated:
            body += "\n\n" + LOCATION
        return body,("" if route and dated else "departure_known_store" if route else "location" if dated else "departure"),False
    if route:
        return route + ("\n\n"+DEPART if step=="departure" and not dated else ""),("departure_known_store" if step=="departure" and not dated else ""),False
    if step == "choose_store" and len(q) <= 15 and not permit and not urgent and not dated:
        return "您可以直接點門市名稱，或告訴我附近的捷運站、火車站或行政區。","choose_store",False
    if dated and step=="departure_known_store":
        return "收到，請帶齊上述文件到剛才那間門市，讓同事按您的行程確認收件與取件時間。","",False
    if (dated and step) or (step.startswith("departure") and re.search(r"還沒|未定|沒買|月底|月初|月中|月[份底]?|\d+[:：點]",q)):
        return "收到，門市會依您的行程確認取件時間。"+LOCATION,"location",False
    for pattern, hint in CITIES:
        if re.search(pattern,q) and (step or len(q)<18):
            return hint+LOCATION,"location",False
    if re.search(r"哪[裡裏間個]|怎[麼樣]去|捷運|導航|門市|車站|我在|我住",q) or (step=="location" and len(q)<=12 and not re.search(r"[?？]|為什麼|可以|護照|拍照|照片|有效|郵寄|[嗎呢]",q)):
        if step=="location":
            return "我幫您找順路的門市。請補充縣市和站名，或點這裡選門市看交通：\n"+DIRECTORY,"location",False
        return NETWORK+LOCATION,"location",False
    if re.fullmatch(r"(你好|您好|哈囉|hello|hi)[!！。～~\s]*",q,re.I):
        return "您好！請問您想辦台胞證、護照，還是越南簽證？","",False
    return None,step,False
