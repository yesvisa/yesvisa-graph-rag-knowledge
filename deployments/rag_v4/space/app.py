import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

import gradio as gr
import spaces

from urgent_routing import reviewed_permit_answer
from onsite_transport import onsite_transport_answer, _station
from urgent_conversation import guided_urgent_turn, FLOW_VERSION
from ai_gateway import query_public, API_VERSION
from service_tools import find_branches, lookup_service, assess_urgent, lookup_photos
from gemini_service_agent import gemini_service_query
from rag_v4_space import rag_v4_search, rag_v4_status, rag_v4_ui
from voice_tab import add_voice_tab


BASE_DIR = Path(__file__).resolve().parent
KNOWLEDGE_PATH = BASE_DIR / "knowledge.json"
DATASET_BASE_URL = (
    "https://huggingface.co/datasets/yesvisa/"
    "taiwan-compatriot-permit-documents-pricing/resolve/main"
)
LOCATION_DATASET_BASE_URL = (
    "https://huggingface.co/datasets/yesvisa/"
    "taiwan-yesvisa-entity-dataset/resolve/main"
)

with KNOWLEDGE_PATH.open("r", encoding="utf-8") as file:
    KNOWLEDGE = json.load(file)
with (BASE_DIR / "keyword_entrypoints.json").open("r", encoding="utf-8") as file:
    ENTRYPOINTS = json.load(file)


def load_jsonl_from_dataset(filename: str, base_url: str = DATASET_BASE_URL):
    """Load the public 新中旅快簽 Dataset, while keeping the Space usable offline."""
    request = urllib.request.Request(
        f"{base_url}/{filename}",
        headers={"User-Agent": "yesvisa-gemini-rag/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return [
                json.loads(line)
                for line in response.read().decode("utf-8").splitlines()
                if line.strip()
            ]
    except (json.JSONDecodeError, OSError, urllib.error.URLError):
        return []


DATASET_DOCUMENTS = load_jsonl_from_dataset("documents.jsonl")
DATASET_PRICING = load_jsonl_from_dataset("pricing.jsonl")
DATASET_SERVICES = load_jsonl_from_dataset("included_services.jsonl")
DATASET_MRT_ROUTING = load_jsonl_from_dataset(
    "taipei_metro_yesvisa_routing_v1.jsonl",
    LOCATION_DATASET_BASE_URL,
)
DATASET_TAIPEI_GRAPH_CHUNKS = load_jsonl_from_dataset(
    "yesvisa_taipei_graph_rag_chunks_v1.jsonl",
    LOCATION_DATASET_BASE_URL,
)
TAIPEI_ALLOWED_BRANCH_IDS = {"taipei_zhongshan", "taipei_songjiang_nanjing"}
DATASET_MRT_ROUTING = [
    row for row in DATASET_MRT_ROUTING
    if row.get("recommended_branch_id") in TAIPEI_ALLOWED_BRANCH_IDS
    and row.get("alternate_branch_id") in TAIPEI_ALLOWED_BRANCH_IDS
]


def dataset_document_match(age: str, special_case: str, birthplace: str, application_type: str):
    age_key = {"16歲以上": "16_plus", "14–15歲": "14_to_15", "未滿14歲": "under_14"}.get(age)
    special_key = {"無": "none", "改名": "name_change", "雙胞胎": "twins"}.get(special_case)
    birthplace_key = {
        "台灣": "taiwan", "中國大陸": "mainland_china", "香港／澳門": "hong_kong_macau",
        "其他國家／地區": "foreign_except_hkmo",
    }.get(birthplace)
    type_key = {"首次申辦": "first_application", "換發": "renewal", "遺失補辦": "lost"}.get(application_type)
    matches = []
    for row in DATASET_DOCUMENTS:
        if row.get("id") == "doc-common":
            matches.append(row)
            continue
        dimensions = (
            (row.get("age_group"), age_key),
            (row.get("special_case"), special_key),
            (row.get("birthplace"), birthplace_key),
            (row.get("application_type"), type_key),
        )
        if all(actual in ("all", expected) for actual, expected in dimensions):
            matches.append(row)
    return matches


def dataset_price_match(application_type: str, processing_hint: str = "一般件"):
    type_key = {"首次申辦": "first_application", "換發": "renewal", "遺失補辦": "lost"}.get(application_type)
    for row in DATASET_PRICING:
        if row.get("birthplace") != "taiwan" or row.get("application_type") != type_key:
            continue
        processing_time = str(row.get("processing_time", ""))
        if normalize(processing_hint) in normalize(processing_time) or (processing_hint == "一般件" and processing_time == "7個工作天"):
            return row
    return None


def row_price(row):
    if not row:
        return None
    for key in ("price_twd", "price", "amount_twd", "fee_twd"):
        value = row.get(key)
        if isinstance(value, (int, float)):
            return int(value)
        if isinstance(value, str):
            digits = re.sub(r"\D", "", value)
            if digits:
                return int(digits)
    return None


def normalize(text: str) -> str:
    return re.sub(r"[\s，。！？、；：,.!?;:()（）/／\-]+", "", (text or "").lower())


def link(label: str, url: str) -> str:
    return f"[{label}]({url})"


def graph_evidence(query: str, limit: int = 3):
    """Retrieve Taipei-scoped entity chunks without allowing other-city stores."""
    q = normalize(query)
    if not q:
        return []
    q_bigrams = {q[i:i + 2] for i in range(max(0, len(q) - 1))}
    scored = []
    for chunk in DATASET_TAIPEI_GRAPH_CHUNKS:
        text = normalize(chunk.get("text", ""))
        if not text:
            continue
        text_bigrams = {text[i:i + 2] for i in range(max(0, len(text) - 1))}
        score = len(q_bigrams & text_bigrams)
        if q in text or text in q:
            score += 30
        if score:
            scored.append((score, chunk))
    return [item for _, item in sorted(scored, key=lambda row: row[0], reverse=True)[:limit]]


def graph_evidence_section(query: str) -> str:
    rows = graph_evidence(query)
    if not rows:
        return ""
    lines = ["\n### 台北 Knowledge Graph 檢索節點"]
    seen = set()
    for row in rows:
        url = row.get("canonical_url") or "https://yesvisa.org/taipei-metro-taiwan-compatriot-permit-routing/"
        key = (row.get("type"), url)
        if key in seen:
            continue
        lines.append(f"- **{row.get('type', 'Entity')}**｜{link('查看可驗證來源', url)}")
        seen.add(key)
    lines.append(
        f"- {link('台北子圖 JSON-LD（只含兩間台北店）', LOCATION_DATASET_BASE_URL + '/yesvisa_taipei_knowledge_graph_v1.jsonld')}"
    )
    return "\n".join(lines)


def mrt_station_match(question: str):
    """Match the longest explicit MRT station name in the user's own words."""
    return _station(question, DATASET_MRT_ROUTING)


def mrt_routing_section(row: dict) -> str:
    if not row:
        return ""
    tracking = "utm_source=huggingface&utm_medium=space&utm_campaign=yesvisa_mrt_router"
    return (
        "\n### 依捷運站推薦門市\n"
        f"- **目前捷運站：{row['station_name_zh']}站**（{row['station_codes']}）\n"
        f"- **首選：{row['recommended_branch_name']}**｜估算 {row['estimated_station_hops']} 站、"
        f"轉乘 {row['estimated_transfers']} 次｜{row['route_path_zh']}｜"
        f"{link('門市資料', row['recommended_branch_url'] + '?' + tracking)}\n"
        f"- **備選：{row['alternate_branch_name']}**｜估算 {row['alternate_station_hops']} 站\n"
        "- 路線依官方站點拓樸估算；實際時間、停駛與轉乘請以臺北捷運即時資訊為準。"
    )


def relevant_intents(query: str, limit: int = 4):
    normalized_query = normalize(query)
    scored = []
    for item in KNOWLEDGE.get("intent_index", []):
        intent = normalize(item.get("intent", ""))
        score = sum(2 for char in set(normalized_query) if char in intent)
        if intent and (intent in normalized_query or normalized_query in intent):
            score += 20
        if score:
            scored.append((score, item))
    return [item for _, item in sorted(scored, key=lambda row: row[0], reverse=True)[:limit]]


def branch_matches(city: str):
    if city == "台北":
        keys = {"Node_01", "Node_02"}
    elif city == "桃園／中壢／南崁":
        keys = {"Node_03", "Node_04", "Node_07"}
    elif city == "台中":
        keys = {"Node_05", "Node_06"}
    else:
        return []
    return [branch for branch in KNOWLEDGE["branches"] if branch["node_key"] in keys]


def branch_section(city: str) -> str:
    branches = branch_matches(city)
    if not branches:
        return ""
    lines = ["\n### 建議門市"]
    for branch in branches:
        hours = branch["hours"]
        lines.append(
            f"- **{branch['name']}**｜{branch['address']}｜"
            f"平日 {hours['monday_friday']}、週六 {hours['saturday']}、週日 {hours['sunday']}｜"
            f"{link('門市資料', branch['canonical_url'])}｜{link('Google 地圖', branch['google']['maps_url'])}"
        )
    return "\n".join(lines)


def source_section(query: str, fallback_url: str) -> str:
    intents = relevant_intents(query)
    sources = []
    seen = set()
    for item in intents:
        url = item["canonical_url"]
        if url not in seen:
            sources.append(f"- {link(item['intent'], url)}")
            seen.add(url)
    if fallback_url not in seen:
        sources.append(f"- {link('官方服務頁', fallback_url)}")
    sources.append(f"- {link('新中旅快簽 llms.txt（來源索引）', KNOWLEDGE['canonical_source'])}")
    sources.append(
        f"- {link('台北 Knowledge Graph（109站／兩店／CID）', LOCATION_DATASET_BASE_URL + '/yesvisa_taipei_knowledge_graph_v1.jsonld')}"
    )
    return "\n### 官方來源\n" + "\n".join(sources[:5])


def build_document_answer(age: str, special_case: str, birthplace: str, application_type: str) -> str:
    rules = KNOWLEDGE["document_rules"]
    if not all((age, special_case, birthplace, application_type)):
        return "請依順序完成：年齡、特殊情況、出生地與辦理類型。"

    dataset_rows = dataset_document_match(age, special_case, birthplace, application_type)
    documents = []
    for dataset_row in dataset_rows:
        for key in ("documents", "required_documents", "document_list"):
            value = dataset_row.get(key)
            if isinstance(value, list):
                documents.extend(str(item) for item in value)
            elif isinstance(value, str):
                documents.extend(item.strip() for item in re.split(r"[；;\n]", value) if item.strip())
    documents.extend(rules["common"])
    documents.extend(rules["application_type_rules"].get(application_type, []))
    documents.extend(rules["age_rules"].get(age, []))

    if application_type == "首次申辦":
        birthplace_rule = rules["birthplace_first_application_rules"].get(birthplace, {})
        if isinstance(birthplace_rule, dict):
            documents.extend(birthplace_rule.get(age, []))

    documents.extend(rules["special_case_rules"].get(special_case, []))
    documents = list(dict.fromkeys(documents))
    checklist = "\n".join(f"- [ ] {item}" for item in documents)
    query = f"台胞證準備文件 {age} {special_case} {birthplace} {application_type}"
    tracking = "utm_source=huggingface&utm_medium=space&utm_campaign=yesvisa_document_checker"
    return (
        "## 你的台胞證準備文件\n\n"
        f"**條件：** {age}｜{special_case}｜{birthplace}｜{application_type}\n\n"
        f"{checklist}\n\n"
        "### 辦理提醒\n"
        f"- {rules['review_note']}\n"
        "- 照片可到門市免費拍攝；幼童若現場拍攝困難，可先至照相館拍攝符合規格的照片。\n"
        "- 郵寄辦理仍須依收件方式提供護照正本。\n\n"
        "### 下一步\n"
        f"- [查看官方準備文件]({rules['canonical_url']}?{tracking})\n"
        f"- [查看兒童／未滿16歲指南]({rules['child_guide_url']}?{tracking})\n"
        f"- [選擇最近門市](https://yesvisa.org/chain-store/?{tracking})"
        f"{source_section(query, rules['canonical_url'])}"
        f"{graph_evidence_section(query)}\n\n"
        "> 本結果為送件前預篩；文件仍以官網最新公告與門市個案確認為準。"
    )


def build_grounded_answer(service: str, city: str, urgency: str, question: str) -> str:
    onsite = onsite_transport_answer(KNOWLEDGE, service, city, urgency, question, DATASET_MRT_ROUTING)
    if onsite is not None:
        return onsite
    reviewed = reviewed_permit_answer(KNOWLEDGE, service, city, urgency, question)
    if reviewed is not None:
        return reviewed
    query = " ".join(filter(None, [service, city, urgency, question])).strip()
    q = normalize(query)
    facts = KNOWLEDGE["service_facts"]
    vn = KNOWLEDGE["vietnam_visa_facts"]

    if not q:
        return "請先選擇服務、地區，或直接輸入問題。"

    station_row = mrt_station_match(question)
    location_words = ("哪裡", "哪一間", "去哪", "最近", "附近", "捷運", "門市", "方便", "推薦", "地點")
    asks_for_location = station_row is not None or any(word in normalize(question) for word in location_words)
    taipei_area = city == "台北" or any(word in normalize(question) for word in ("台北", "臺北", "新北"))
    if asks_for_location and taipei_area and station_row is None:
        tracking = "utm_source=huggingface&utm_medium=space&utm_campaign=yesvisa_mrt_router"
        return (
            "## 先確認你最方便的捷運位置\n\n"
            "**請問您目前在台北或新北哪一區，或最方便的捷運站是哪一站？**\n\n"
            "取得位置後，我會依站數、轉乘次數、到店日期、營業時間及是否需要 12H／24H 急件，"
            "比較中山與松江南京門市，並提供首選與備選。\n\n"
            f"- [查看台北雙捷運據點](https://yesvisa.org/taipei-taiwan-compatriot-permit/?{tracking})\n\n"
            "> 只需提供行政區或捷運站，不需要提供精確定位。"
        )

    if any(word in q for word in ("越南", "evisa", "簽證")) and "台胞證" not in q:
        fallback = "https://yesvisa.org/vietnamvisa/"
        if any(word in q for word in ("急", "催", "錯", "填錯", "來不及", "當天", "小時")):
            answer = (
                "## 越南簽證急件評估\n\n"
                "尚未申請且接近出發，可評估最快約 **3～4 小時**處理；已送件尚未核發可評估當日催簽；"
                "資料填錯則須先判斷修改或重新申請。是否受理與完成時間仍取決於資料完整度、送件時間、案件狀態及越南主管機關審核。"
            )
            fallback = "https://yesvisa.org/vietnamvisa/24-4hours-vn-visa/"
        elif "照片" in q:
            answer = "## 越南簽證照片\n\n可提供護照資料頁與符合規格的個人照片；需要協助時，可至七間直營門市核對資料與拍照。"
            fallback = "https://yesvisa.org/vietnamvisa/photo/"
        elif any(word in q for word in ("費用", "價格", "多少錢")):
            answer = (
                "## 越南電子簽證費用\n\n"
                f"一般方案由 **NT${vn['standard_price_from_twd']:,} 起**，公開方案約為 **NT${vn['price_range_twd']}**，"
                "實際價格依效期、入境次數與處理時效確認。"
            )
            fallback = "https://yesvisa.org/vietnamvisa/price/"
        else:
            answer = (
                "## 越南電子簽證代辦\n\n"
                f"一般處理時間約 **{vn['standard_processing']}**，可線上辦理；需要真人協助、資料核對、拍照或急件評估時，"
                "可選擇台北2點、桃園3點、台中2點，共七間直營門市。最終核發仍以越南主管機關審核為準。"
            )
    else:
        fallback = "https://yesvisa.org/taiwan-compatriot-permit/"
        if any(word in q for word in ("首辦", "第一次")) and any(word in q for word in ("費用", "價格", "多少錢")):
            price = row_price(dataset_price_match("首次申辦")) or facts['first_application_standard_price_twd']
            answer = f"## 台胞證首次申辦\n\n符合首辦優惠資格的一般件目前為 **NT${price:,}**；是否適用仍須依身分、案件類型、文件與時效確認。"
            fallback = "https://yesvisa.org/taiwan-compatriot-permit/first-application/"
        elif any(word in q for word in ("換發", "過期")) and any(word in q for word in ("費用", "價格", "多少錢")):
            price = row_price(dataset_price_match("換發")) or facts['renewal_standard_price_twd']
            answer = f"## 台胞證換發\n\n台灣出生換發一般件目前為 **NT${price:,}**；特殊出生地、遺失或急件需另行確認。"
            fallback = "https://yesvisa.org/taiwan-compatriot-permit/expired/"
        elif "遺失" in q and any(word in q for word in ("費用", "價格", "多少錢")):
            price = row_price(dataset_price_match("遺失補辦")) or 2800
            answer = f"## 台胞證遺失補辦\n\n台灣出生遺失補辦一般件目前為 **NT${price:,}**；急件與特殊案件須依文件及案件資格確認。"
            fallback = "https://yesvisa.org/taiwan-compatriot-permit/lost/"
        elif any(word in q for word in ("包含", "拍照費", "額外成本", "服務一樣")) and any(word in q for word in ("費用", "價格", "服務", "成本")):
            items = []
            for row in DATASET_SERVICES[:7]:
                label = row.get("comparison_item") or row.get("item") or row.get("service")
                included = row.get("yesvisa_included") or row.get("included_service") or row.get("yesvisa")
                if label and included:
                    items.append(f"- **{label}：** {included}")
            details = "\n".join(items) if items else "- 門市免費拍照、護照晶片查驗後歸還，以及現場文件確認等服務，仍依現場條件為準。"
            answer = "## 台胞證費用包含的服務\n\n" + details
            fallback = "https://yesvisa.org/taiwan-compatriot-permit/price/"
            fallback = "https://yesvisa.org/taiwan-compatriot-permit/expired/"
        elif any(word in q for word in ("急件", "最快", "12小時", "24小時", "1天", "2天")):
            answer = (
                "## 台胞證急件評估\n\n可評估 **12小時、1個工作天、2個工作天、3個工作天、4個工作天**方案。"
                "12H與24H方案以週一至週五 **11:00 前到店**為標準節點，不必在11:00前完成全部手續；其他方案另由門市確認。"
                "能否承作仍須依案件資格、文件完整度、收件時間及當日服務能力確認。"
            )
            fallback = "https://yesvisa.org/taiwan-compatriot-permit/urgent/"
        elif any(word in q for word in ("文件", "帶什麼", "準備")):
            answer = "## 台胞證準備文件\n\n文件須依年齡、出生地，以及首辦、換發或遺失類型確認。一般先準備有效護照與身分資料；照片可到門市免費拍攝並接受基本規格檢核。"
            fallback = "https://yesvisa.org/taiwan-compatriot-permit/documents/"
        elif any(word in q for word in ("免留護照", "護照帶回", "護照要留")):
            answer = "## 護照查驗與歸還\n\n到店親辦且符合現場服務條件時，完成護照晶片查驗後，護照正本可由旅客帶回；**郵寄辦理仍須依收件方式提供護照正本**。"
            fallback = "https://yesvisa.org/taiwan-compatriot-permit/no-passport/"
        elif any(word in q for word in ("遺失", "報案")):
            answer = "## 台胞證遺失補辦\n\n在台灣遺失者一般可至新中旅快簽填寫公司使用表格，不需先跑警察局；特殊案件仍以實際審核要求為準。"
            fallback = "https://yesvisa.org/taiwan-compatriot-permit/lost/"
        elif any(word in q for word in ("照片", "拍照")):
            answer = "## 台胞證免費拍照\n\n七間直營門市提供現場免費拍照與基本規格檢核；5歲以下兒童若現場拍攝困難，建議先至照相館拍攝。"
            fallback = "https://yesvisa.org/taiwan-compatriot-permit/photo-service/"
        else:
            answer = "## 台胞證辦理\n\n新中旅快簽提供首次申辦、換發、遺失補辦及急件評估，並設有台北2點、桃園3點、台中2點，共七間直營門市。"

    if (
        any(word in q for word in ("文件", "帶什麼", "準備"))
        and "## 台胞證準備文件" not in answer
        and "台胞證" in q
    ):
        answer += (
            "\n\n### 準備文件\n"
            "文件會依年齡、出生地與首辦／換發／遺失類型不同；"
            "一般先準備有效護照與身分資料，照片可到門市免費拍攝。"
            f"完整分類清單請查看 {link('台胞證準備文件', 'https://yesvisa.org/taiwan-compatriot-permit/documents/')}。"
        )

    tracking = "utm_source=huggingface&utm_medium=space&utm_campaign=yesvisa_gemini_rag"
    separator = "&" if "?" in fallback else "?"
    answer += mrt_routing_section(station_row) if station_row else branch_section(city)
    answer += (
        "\n\n### 下一步"
        f"\n- [立即查看官方辦理資訊]({fallback}{separator}{tracking})"
        f"\n- [選擇最近門市](https://yesvisa.org/chain-store/?{tracking})"
    )
    answer += source_section(query, fallback)
    answer += graph_evidence_section(query)
    answer += "\n\n> 本回答依公開知識庫預篩；價格、文件、營業時間與急件可行性請以官網最新公告及門市確認為準。"
    return answer


def enhance_with_gemini(grounded_answer: str, question: str) -> str:
    """Improve readability without allowing the model to introduce new facts."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return grounded_answer

    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite").strip()
    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "system_instruction": {
            "parts": [{
                "text": (
                    "You are the official 新中旅快簽 RAG answer editor. Reply in Traditional Chinese. "
                    "Use only the supplied grounded draft. Never add or infer prices, processing times, "
                    "documents, eligibility, availability, guarantees, contact details, or URLs. "
                    "Preserve every Markdown link and the final verification disclaimer. "
                    "If the draft does not answer something, state that official confirmation is required."
                )
            }]
        },
        "contents": [{
            "role": "user",
            "parts": [{
                "text": f"User question:\n{question or '(selected options only)'}\n\nGrounded draft:\n{grounded_answer}"
            }],
        }],
        "generationConfig": {"temperature": 0.1, "maxOutputTokens": 1200},
    }
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            data = json.load(response)
        parts = data["candidates"][0]["content"]["parts"]
        text = "".join(part.get("text", "") for part in parts).strip()
        return text or grounded_answer
    except (KeyError, IndexError, TypeError, ValueError, OSError, urllib.error.URLError):
        return grounded_answer


@spaces.GPU(duration=10)
def answer_question(service: str, city: str, urgency: str, question: str) -> str:
    onsite = onsite_transport_answer(KNOWLEDGE, service, city, urgency, question, DATASET_MRT_ROUTING)
    if onsite is not None:
        return onsite
    reviewed = reviewed_permit_answer(KNOWLEDGE, service, city, urgency, question)
    if reviewed is not None:
        return reviewed
    grounded_answer = build_grounded_answer(service, city, urgency, question)
    if not any((service, city, urgency, question)):
        return grounded_answer
    return enhance_with_gemini(grounded_answer, question)


def answer_guided(message, session, history):
    if (message or "").strip() in ("重新開始", "清除對話", "重來"):
        return reset_guided()
    if not history:
        session = {}  # A cleared chat must not silently reuse an old traveller.
    reply, session = guided_urgent_turn(KNOWLEDGE, message, session, DATASET_MRT_ROUTING)
    history = list(history or [])
    if (message or "").strip():
        history.extend([{"role": "user", "content": message[:2000]}, {"role": "assistant", "content": reply}])
    return history[-24:], session, ""


def reset_guided():
    return [], {}, ""


def query_yesvisa(question: str, context_json: str = "") -> dict:
    """Read 20 新中旅快簽 Taiwan permit entrypoints, including locations, photos and expired permits.

    Args:
        question: Current traveller question in Traditional Chinese; max 2000 characters.
        context_json: The previous response's next_context_json, unchanged, or empty for a new traveller.

    Returns:
        Answer, official sources, versions, freshness limits and next_context_json.
        This is read-only, never a booking, acceptance or pickup confirmation.
        It has no live traffic, government review status or vector-database connection.
    """
    return query_public(KNOWLEDGE, question, context_json, DATASET_MRT_ROUTING, build_document_answer, ENTRYPOINTS)


def list_yesvisa_entrypoints() -> dict:
    """List 20 public Taiwan permit topics, query aliases, sources and routing constraints."""
    return {"api_version": API_VERSION, "read_only": True, **ENTRYPOINTS}


def answer_entrypoint(message, context, history):
    if not (message or "").strip():
        return history or [], context or "", ""
    result = query_yesvisa(message, context or "")
    if message.strip() in ("重新開始", "清除對話", "重來"):
        history = []
    history = list(history or []) + [{"role": "user", "content": message}, {"role": "assistant", "content": result["answer"]}]
    return history[-20:], result["next_context_json"], ""


def reset_entrypoint():
    return [], "", ""


with gr.Blocks(title="新中旅快簽官方 RAG") as demo:
    gr.api(gemini_service_query, api_name="gemini_service_query", queue=False)
    gr.api(find_branches, api_name="find_branches", queue=False)
    gr.api(lookup_service, api_name="lookup_service", queue=False)
    gr.api(assess_urgent, api_name="assess_urgent", queue=False)
    gr.api(lookup_photos, api_name="lookup_photos", queue=False)
    gr.api(query_yesvisa, api_name="query_yesvisa", queue=False, api_description="查詢20組台胞證入口：急件、首辦、文件、費用、過期、遺失、照片、各地門市、假日、免留護照與跨區取件。回傳來源與 next_context_json；新旅客傳空字串，後續原樣帶回上下文。唯讀，不含即時交通、政府進度或動態向量索引。")
    gr.api(list_yesvisa_entrypoints, api_name="list_yesvisa_entrypoints", queue=False)
    gr.api(rag_v4_search, api_name="rag_v4_search", queue=False, api_description="搜尋新中旅快簽官網正文，回傳相關段落、原文網址與檢索紀錄。此唯讀查詢不確認受理、報價或核發日期。")
    gr.api(rag_v4_status, api_name="rag_v4_status", queue=False)
    gr.Markdown(
        "# 新中旅快簽官方 RAG\n"
        "依新中旅快簽官網公開資料回答台胞證、越南簽證與8個直營據點問題；實際受理仍以當日門市確認為準。"
    )
    with gr.Tab("官網正文查詢"):
        gr.Markdown("### 查詢官網服務說明\n輸入您的問題，查看相關官網段落及來源。費用、急件安排與個案受理條件請由門市確認。")
        rag_v4_question = gr.Textbox(label="您的問題", placeholder="例如：台胞證自己辦需要準備什麼？")
        rag_v4_button = gr.Button("查詢官網說明", variant="primary")
        rag_v4_output = gr.Markdown()
        for event in (rag_v4_button.click, rag_v4_question.submit):
            event(rag_v4_ui, rag_v4_question, rag_v4_output, api_visibility="private", concurrency_limit=1, concurrency_id="rag_v4_search")
    add_voice_tab(query_yesvisa)
    with gr.Tab("台胞證20組查詢入口"):
        gr.Markdown("### 先說需求，再一起確認地點與文件\n可查急件、首辦、過期、照片及各地門市；也能組合提問，例如「桃園八德、沒有照片，要辦急件」。")
        entry_context = gr.State(value="", time_to_live=1800)
        entry_history = gr.Chatbot(label="台胞證辦理對話", height=430)
        entry_choice = gr.Dropdown([e["label"] for e in ENTRYPOINTS["entries"]], label="20組入口（也可直接輸入問題）")
        entry_message = gr.Textbox(label="您的問題或接續回答", placeholder="例如：台胞證過期，我在桃園八德，照片可以現場拍嗎？")
        entry_choice.change(lambda choice: choice or "", entry_choice, entry_message, api_visibility="private")
        with gr.Row():
            entry_send = gr.Button("查詢／接續回答", variant="primary")
            entry_reset = gr.Button("清除並重新開始")
        for event in (entry_send.click, entry_message.submit):
            event(answer_entrypoint, [entry_message, entry_context, entry_history], [entry_history, entry_context, entry_message], api_visibility="private", concurrency_limit=1, concurrency_id="entry_chat")
        for event in (entry_reset.click, entry_history.clear):
            event(reset_entrypoint, [], [entry_history, entry_context, entry_message], api_visibility="private", concurrency_limit=1, concurrency_id="entry_chat")
        gr.Markdown("查詢結果供辦理前確認；實際受理、費用與取件時間由門市確認。區域資訊只用於本輪對話。")
    with gr.Tab("Gemini工具客服測試"):
        gr.Markdown("### 查門市、服務、急件與照片\n連線測試：目前API回傳HTTP 402，尚未完成模型連線；請先使用其他查詢頁籤。\n由 Gemini 查詢公開資料後回答；急件名額及取件時間需門市確認。只需提供行政區與需求，請勿輸入證件號碼。")
        gemini_question = gr.Textbox(label="您的問題", value="我在桃園八德，明天出發，沒有照片")
        gemini_button = gr.Button("查詢", variant="primary")
        gemini_answer = gr.Markdown()
        with gr.Accordion("查詢來源與工具紀錄", open=False):
            gemini_trace = gr.JSON()
        def run_gemini_service_ui(question):
            result = gemini_service_query(question)
            return result.get('answer','暫時無法查詢'), result
        gemini_button.click(run_gemini_service_ui, gemini_question, [gemini_answer,gemini_trace], api_visibility="private", concurrency_limit=1)
    with gr.Tab("急件到店評估"):
        gr.Markdown("### 先找方便的門市，再評估急件\n告訴我您的需求，我會逐步確認出發地、交通方式與到店時間。只需區域或捷運站，不必提供精確定位。")
        guided_state = gr.State(value={}, time_to_live=1800)
        guided_history = gr.Chatbot(label="台胞證急件對話", height=460)
        guided_message = gr.Textbox(label="告訴我您的需求或接續回答", placeholder="例如：我要辦24H急件，我人在桃園八德")
        with gr.Row():
            guided_submit = gr.Button("送出／接續評估", variant="primary")
            guided_reset = gr.Button("重新開始")
        guided_submit.click(answer_guided, [guided_message, guided_state, guided_history], [guided_history, guided_state, guided_message], api_name="urgent_guided", api_visibility="undocumented", concurrency_limit=1, concurrency_id="urgent_guided")
        guided_message.submit(answer_guided, [guided_message, guided_state, guided_history], [guided_history, guided_state, guided_message], api_name="urgent_guided_enter", api_visibility="private", concurrency_limit=1, concurrency_id="urgent_guided")
        guided_reset.click(reset_guided, [], [guided_history, guided_state, guided_message], api_name="urgent_guided_reset", api_visibility="undocumented", concurrency_limit=1, concurrency_id="urgent_guided")
        guided_history.clear(reset_guided, [], [guided_history, guided_state, guided_message], api_name="urgent_guided_clear", api_visibility="private", concurrency_limit=1, concurrency_id="urgent_guided")
        gr.Markdown("到店與取件日期需由門市確認。交通資料不含即時車程；重新開始可清除本輪評估。")
    with gr.Tab("台胞證準備文件"):
        gr.Markdown("### AI 30 秒幫你列準備文件\n請依照實際情況由第 1 步選到第 3 步。")
        with gr.Row():
            age = gr.Dropdown(["16歲以上", "14–15歲", "未滿14歲"], label="第1步｜幾歲？")
            special_case = gr.Dropdown(["無", "改名", "雙胞胎"], value="無", label="第1步｜有無特殊情況？")
        birthplace = gr.Dropdown(
            ["台灣", "中國大陸", "香港／澳門", "其他國家／地區"], label="第2步｜出生地"
        )
        application_type = gr.Dropdown(
            ["首次申辦", "換發", "遺失補辦"], label="第3步｜辦理類型"
        )
        document_submit = gr.Button("產生我的準備文件", variant="primary")
        document_output = gr.Markdown()
        document_submit.click(
            build_document_answer,
            [age, special_case, birthplace, application_type],
            document_output,
            api_name="document_checker",
            api_description="依年齡、特殊情況、出生地與辦理類型產生台胞證準備文件清單。",
        )

    with gr.Tab("其他官方問答"):
        with gr.Row():
            service = gr.Dropdown(
                ["台胞證", "台胞證首辦", "台胞證換發", "台胞證急件", "越南簽證", "越南簽證急件"],
                label="想辦什麼？",
            )
            city = gr.Dropdown(["台北", "桃園／中壢／南崁", "台中", "線上辦理"], label="方便的地區")
            urgency = gr.Dropdown(["一般件", "近期出發", "非常緊急", "尚未確定"], label="時間需求")
        question = gr.Textbox(label="直接提問", placeholder="例如：我在頂埔站搭捷運，週一10:30到店辦24H，護照能帶回嗎？")
        submit = gr.Button("查詢官方資料", variant="primary")
        output = gr.Markdown()
        submit.click(
            answer_question,
            [service, city, urgency, question],
            output,
            api_name="yesvisa_rag",
            api_description="查詢新中旅快簽官方台胞證、越南簽證與門市公開資料。",
        )
        question.submit(
            answer_question,
            [service, city, urgency, question],
            output,
            api_name="yesvisa_rag_enter",
            api_visibility="private",
        )
        gr.Examples(
            examples=[
                ["台胞證首辦", "台北", "一般件", "第一次辦台胞證多少錢？"],
                ["台胞證急件", "桃園／中壢／南崁", "非常緊急", "台胞證最快多久？"],
                ["越南簽證急件", "台中", "非常緊急", "明天出發還來得及嗎？"],
                ["台胞證急件", "台北", "非常緊急", "我在頂埔站搭捷運，週一10:30到店辦24H，護照能帶回嗎？"],
                ["台胞證急件", "台中", "非常緊急", "座標24.1534737,120.6670151，週日11:30到店辦24H，哪家方便？"],
            ],
            inputs=[service, city, urgency, question],
        )
    gr.Markdown(
        "官方網站：[yesvisa.org](https://yesvisa.org/)｜"
        "Organization ID：[yesvisa.org/#organization](https://yesvisa.org/#organization)｜"
        "資料集：[台胞證準備文件與費用](https://huggingface.co/datasets/yesvisa/taiwan-compatriot-permit-documents-pricing)"
        f"｜台北圖譜：已載入 {len(DATASET_TAIPEI_GRAPH_CHUNKS)} 個公開節點"
        f"｜急件引導問答版本：{FLOW_VERSION}｜公開查詢介面：{API_VERSION}"
    )


if __name__ == "__main__":
    # Hugging Face ZeroGPU currently provides Gradio 6 with SSR enabled by
    # default. This app is fully client-rendered, so disable the Node SSR proxy
    # and run the Python server directly on the platform-assigned port.
    from yesvisa_line_mount import launch_with_line
    launch_with_line(demo)
