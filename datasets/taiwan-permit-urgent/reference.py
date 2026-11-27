"""Offline reference for normalized LINE/RAG slots. Uses only Python 3.9+ stdlib."""
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import json
import re

ROOT=Path(__file__).resolve().parent
KB=json.loads((ROOT/"intents.json").read_text())
TZ=ZoneInfo(KB["timezone"])
INDEX={i["intent_key"]:i for i in KB["intents"]}
BRANCHES={b["branch_key"]:b for b in KB["branches"]}

def local(value):
    dt=datetime.fromisoformat(value.replace("Z","+00:00"))
    if dt.tzinfo is None:
        raise ValueError("時間必須包含時區")
    return dt.astimezone(TZ)

def route(question):
    patterns=[("cross-region-pickup",r"跨區|跨店|異地|改店|機場.*取|台中辦.*取"),
              ("price",r"費用|價格|多少錢|拍照|照相|重拍"),
              ("lost",r"遺失|洗壞|破損|毀損|不見|舊卡|剩不到半年"),
              ("urgent",r"12\s*[Hh]|24\s*[Hh]|小時|隔日|11點|[234]天件|今晚|趕.*飛|幾點拿|週四.*飛|最早.*(?:拿到|取件)|最快.*(?:拿到|取件)"),
              ("holiday-service",r"開|營業|下班|到店|領件|取件|週末|投票|新埔|週六|週日|連假")]
    return next((key for key,pat in patterns if re.search(pat,question)),None)

def fmt_hours(intervals):
    return "、".join("–".join(w) for w in intervals)

def branch_state(key,on,c):
    """Resolve activation, a date-specific override, then weekly hours. None means unknown."""
    b=BRANCHES[key]
    weekly=b["weekly_hours"]
    fact=c.get("opening",{}).get(key,{})
    if b["status"]=="announced":
        if on < b["scheduled_open_date"]:
            return "before_opening",None
        if not (fact.get("source") and fact.get("verified_at") and fact.get("actual_open_date") and fact["actual_open_date"]<=on):
            return "activation_unverified",None
        weekly=fact.get("weekly_hours")
    # A caller supplies the latest verified override for this branch and date, if any.
    event=c.get("branch_notices",{}).get(on,{}).get(key)
    if event and event.get("source") and event.get("verified_at"):
        return event["counter"],event.get("hours")
    event=next((e for e in KB["calendar"]["exceptions"] if e["date"]==on and key in e["branches"]),None)
    if event:
        return event["counter"],event["hours"]
    if c.get("date_class",{}).get(on)!="ordinary" or weekly is None:
        return "hours_unverified",None
    dow=date.fromisoformat(on).weekday()
    interval=weekly.get("sunday" if dow==6 else "saturday" if dow==5 else "monday_friday")
    if interval is None: return "hours_unverified",None
    return ("open" if interval else "closed"),interval

def in_window(time,slots):
    return bool(slots and any(start<=time<end for start,end in slots))

def next_step_for_branch(key,state):
    name=BRANCHES[key]["name"]
    return {"before_opening":"板橋新埔預定12月18日開幕，這天尚未開放到店。可先用 LINE 預審，或選台北中山、松江南京。",
            "activation_unverified":"板橋新埔已到預定開幕日，實際開幕與當日服務時段仍須向門市確認。可先用 LINE 詢問，或改洽台北中山、松江南京。",
            "hours_unverified":name+"當日營業時段待確認，請先用 LINE 查當日公告。",
            "closed":name+"當日公休，請改約可辦理或可領件的日期。",
            "open_hours_unverified":name+"當日營業，公告未列時段，出發前請先用 LINE 確認。"}[state]

def counter(c):
    on=c["visit_date"]
    key=c.get("branch")
    if not key:
        states={k:branch_state(k,on,c) for k in BRANCHES}
        available={k:(s,h) for k,(s,h) in states.items() if s in ("open","open_hours_unverified")}
        if available:
            timing={fmt_hours(h) if h else None for _,h in available.values()}
            names="、".join(BRANCHES[k]["name"] for k in available)
            detail=next(iter(timing)) if len(timing)==1 else None
            if detail: return "open_list",f"{on} 可到{names}，營業時段 {detail}。"
            times="、".join(BRANCHES[k]["name"]+" "+fmt_hours(h) for k,(_,h) in available.items() if h)
            return "open_list",f"{on} 營業門市有{names}。"+(times+"。" if times else "")+"若公告未列時段，請先用 LINE 確認。"
        if all(states[k][0]=="closed" for k in BRANCHES if k!="xinpu") and states["xinpu"][0]=="before_opening":
            return "all_closed",f"{on} 七間門市公休，當天暫停臨櫃送件與取件。"
        return "verify_hours","請指定門市並先確認當日特殊營業公告。"
    state,hours=branch_state(key,on,c)
    if state!="open":
        return state,next_step_for_branch(key,state)
    name=BRANCHES[key]["name"]
    if c.get("visit_time") and not in_window(c["visit_time"],hours):
        return "outside_hours",f"{name}當日營業時段為 {fmt_hours(hours)}，您預計到店時已在時段外。"
    msg=f"{name}當日營業時段為 {fmt_hours(hours)}。"
    if c.get("purpose")=="pickup":
        if not c.get("ready_notice") or c.get("locked_branch")!=key:
            return "verify_pickup",msg+"請先核對完成通知及收件時指定的取件門市。"
        return "pickup_window",msg+"已收到完成通知，請在指定門市的可領時段攜取件憑證領件。"
    return "counter_window",msg+"可到店確認文件與收件；製證工作天另計。"

def is_processing_day(on,c):
    for e in KB["calendar"]["exceptions"]:
        if e["date"]==on and e.get("processing_day") is False: return False
    if date.fromisoformat(on).weekday()>=5: return False
    return c.get("processing_days",{}).get(on)

def urgent(c):
    plan=c.get("plan"); timestamp=c.get("arrival_at")
    if not timestamp or not plan:
        deadline_note=""
        if c.get("wanted_pickup_date"):
            date_key=c["wanted_pickup_date"]
            event=next((e for e in KB["calendar"]["exceptions"] if e["date"]==date_key and e["counter"]=="closed" and set(e["branches"])=={k for k in BRANCHES if k!="xinpu"}),None)
            if event: deadline_note=f"{date_key} 七店公休，須先評估提前領件。"
        return "ask_schedule",deadline_note+"您哪一天幾點出發、最晚幾點要拿到證件？也請告訴我能到哪間門市、幾點能到及方便領件的時段，我們才能比較可行方案。"
    dt=local(timestamp); on=dt.date().isoformat(); tm=dt.strftime("%H:%M")
    key=c.get("intake_branch")
    if key:
        state,h=branch_state(key,on,c)
        if state!="open": return state,next_step_for_branch(key,state)
        if not in_window(tm,h): return "outside_hours",f'{BRANCHES[key]["name"]}當日營業 {fmt_hours(h)}，請調整到店時間。'
    else: return "ask_branch","請告訴我可到店的區域或門市，才能確認收件時段。"
    if plan not in KB["plans"]: return "ask_plan","請確認希望的方案或最晚領件時間。"
    limit=KB["plans"][plan]["arrival_before"]
    if not limit:
        return "business_days",f'{KB["plans"][plan]["label"]}可在門市營業時間內到店，沒有固定11:00截止；送件當日及例假日不算一般製證工作天。'
    if is_processing_day(on,c) is not True:
        return "workday_review","當天的工作日急件時效須重新確認。門市可依營業安排協助收件，請用 LINE 核對可送件及可取件的日期。"
    if tm>=limit:
        return "cutoff_review","已到或已過工作日上午11:00的到店節點，請用 LINE 提供文件與最晚取件時間，讓門市重估可接的方案。"
    if c.get("precheck_issue") or c.get("documents_ready") is False:
        return "case_review","文件或資格仍待確認，請先用 LINE 預審，補齊後由門市重新評估可用時效。"
    if key=="xinpu" and plan not in c.get("opening",{}).get(key,{}).get("services_confirmed",[]):
        return "service_review","新埔營業與急件受理須分別確認，請用 LINE 核對當日可辦方案。"
    prefix="工作日上午11:00前到店即可，手續可在到店後接著完成。"
    if plan=="12H":
        return "conditional_12h",prefix+"若文件齊全、資格及當日名額、物流與人力都符合，最快可評估當日晚間取件；請提供出發與最晚取件時間。"
    if plan=="2D":return "conditional_2d",prefix+"符合資格可評估2個工作天；送件當天、週末與假日不計，指定門市另確認領件。"
    target=(dt.date()+timedelta(days=1)).isoformat()
    pickup_key=c.get("pickup_branch",key)
    state,h=branch_state(pickup_key,target,c)
    if pickup_key != key and not c.get("transfer_confirmed"):
        return "transfer_review","跨區取件須在收件時確認指定門市及物流，請先確認再估領件時間。"
    if state!="open":return "pickup_date_review",f"{target} 預定取件店"+next_step_for_branch(pickup_key,state)+"請在收件時重排可領時段。"
    if c.get("date_class",{}).get(target)!="ordinary" or c.get("long_break") or (date.fromisoformat(target).weekday()<5 and is_processing_day(target,c) is not True):
        return "pickup_date_review","遇到特殊日期或連休，須另確認製證、物流及指定門市的實際領件時段。"
    if not in_window("11:00",h):
        return "pickup_date_review",f"{target} 指定門市在預估領件時間未開放，請於收件時確認可領時段。"
    due=c.get("need_by")
    estimated=local(target+"T11:00:00+08:00")
    if due and local(due)<estimated:
        return "deadline_miss",f"24小時件原則在{target}上午11:00才可望領件，晚於您的期限。請先用 LINE 評估更早的方案及實際領件地點。"
    return "conditional_24h",prefix+f"文件與資格符合時，24小時件原則{target}上午11:00可望於{BRANCHES[pickup_key]['name']}領件。請在收件時確認，等完成通知後再前往。"

def incident(c):
    kind=c.get("case_type")
    if c.get("loss_location") not in (None,"TW") and kind in ("lost","valid_lost_tw"):
        return "overseas","在境外遺失請先依所在地程序處理；若人在中國大陸，先洽當地出入境管理單位並與承運方確認返程證件。"
    if kind=="damaged":return "damage_review","請保留損毀舊卡，連同有效護照與身分證件帶到門市，先確認案件分類，再確認可辦急件與費用。"
    if kind in ("expired_lost","short_validity"):return "expiry_review","請先確認舊證到期日與是否仍在手上，再依效期與換發條件核對文件及費用。"
    if kind=="valid_lost_tw" and c.get("loss_location")=="TW":
        return "taiwan_loss","在台灣遺失仍有效的台胞證，可到門市填專用遺失聲明，免先取警察報案單。請備有效護照與身分證件，急件依文件、資格及名額確認。"
    return "ask_loss","請先告訴我遺失地點、舊卡是否仍在和原來的有效期限。"

def quote(c):
    photo="符合門市台胞證方案可現場免費拍照一次並檢查規格，重拍另依門市確認。"
    if c.get("photo_only"):return "photo",photo
    kind=c.get("case_type");plan=c.get("plan")
    if kind=="first" and (local(c.get("arrival_at",c["now"])).date().isoformat()>KB["prices"]["first_offer_valid_through"] or c.get("first_eligible") is not True):
        return "price_review","請先確認首辦優惠資格與適用日期，再依最新價目報價。"+photo
    if c.get("birthplace")!="TW" or c.get("special_case") is not False or kind not in ("first","renewal","valid_lost_tw") or plan not in KB["prices"]["rows"] or (kind=="valid_lost_tw" and c.get("loss_location")!="TW"):
        return "price_review","請先核對出生地、案件分類、特殊身分及所需時效，再依符合的方案報價。"+photo
    n=KB["prices"]["rows"][plan][kind]
    return "reference_quote",f"{KB['plans'][plan]['label']}每件參考價為 NT${n:,}，以門市核對資格、文件與最新價目為準。"+photo

def transfer(c):
    if c.get("stage") in ("intake","submitted","ready_notified","collected") and (not c.get("locked_branch") or c.get("locked_branch")!=c.get("pickup_branch")):
        return "locked","取件門市須在收件時確認。已收件後臨時改店不適用，請依原指定門市與完成通知領件。"
    plan=c.get("plan")
    if not plan:return "ask_plan","跨區限符合條件的3天以下急件。您辦的是哪個方案，希望在哪一間取件？"
    if plan not in KB["rules"]["pickup"]["eligible_plans"]: return "ineligible","跨區限符合條件的3天以下急件（含3天），4天件與一般件不適用。"
    k=c.get("pickup_branch");on=c.get("pickup_date")
    if k and on:
        state,h=branch_state(k,on,c)
        if state!="open":return state,next_step_for_branch(k,state)+"請在收件時另確認可行取件安排。"
        if c.get("pickup_time") and not in_window(c["pickup_time"],h):return "outside_hours","指定門市在預定取件時間未營業，請在收件時另確認取件時段。"
        if k=="xinpu" and "cross-region-pickup" not in c.get("opening",{}).get(k,{}).get("services_confirmed",[]):
            return "service_review","板橋新埔當日營業，跨區交付服務與物流須另向門市確認。"
    return "conditional_pickup","這個方案在3天以下（含3天），可先評估跨區。請在收件時確認指定門市、物流與可領時段；收到完成通知後攜憑證前往。"

HANDLERS={"urgent":urgent,"holiday-service":counter,"lost":incident,"price":quote,"cross-region-pickup":transfer}
def answer(question,context):
    c=dict(context)
    now=local(c["now"])
    topic=c.get("primary_intent") or route(question)
    if topic=="holiday-service" and not c.get("visit_date") and not c.get("visit_at"):
        offsets={"現在":0,"今天":0,"明天":1,"後天":2,"大後天":3}
        words=re.findall(r"大後天|後天|明天|今天|現在",question)
        shifts={offsets[word] for word in words}
        if len(shifts)>1:
            return dict(intent=topic,canonical_url=INDEX[topic]["canonical_url"],outcome="ask_visit_date",text="您想查哪一天到店送件或領件？出發日也可以另外告訴我。")
        if shifts:
            c["visit_date"]=(now.date()+timedelta(days=shifts.pop())).isoformat()
        if "現在" in words and not c.get("visit_time"):
            c["visit_time"]=now.strftime("%H:%M")
    c.setdefault("visit_date",now.date().isoformat())
    if c.get("visit_at"):
        visit=local(c["visit_at"])
        c["visit_date"]=visit.date().isoformat()
        c["visit_time"]=visit.strftime("%H:%M")
    if "wanted_pickup_date" not in c and "週六" in question and not any(s in question for s in ("一般","下週","下下","上週")):
        c["wanted_pickup_date"]=(now.date()+timedelta(days=(5-now.weekday())%7)).isoformat()
    if topic not in HANDLERS:
        return dict(intent=None,canonical_url=None,outcome="clarify",text="您想確認辦理時效、門市時間、補辦、跨區取件，還是費用與拍照？")
    code,msg=HANDLERS[topic](c)
    if topic=="urgent" and re.search(r"哪(?:一)?間.*(?:最早|最快)|(?:最早|最快).*哪(?:一)?間",question):
        msg+=" 請告訴我們所在城市，由門市比對配送及可領件時段。"+KB["sources"]["urgent_locations"]["url"]
    parts=[msg]
    for side in dict.fromkeys(c.get("additional_intents",[])):
        if side in HANDLERS and side!=topic:
            parts.append(HANDLERS[side](c)[1])
    return dict(intent=topic,canonical_url=INDEX[topic]["canonical_url"],outcome=code,text=" ".join(parts))
