# 新中旅快簽｜台胞證急件客服知識包

官網與來源表於 2026 年 11 月 27 日複核，七店 Google 特殊營業時間核對日為 11 月 26 日。日期、到店及領件時間均採台灣時間。版本 2026-11-27.1。這份交付涵蓋五種意圖、七間已營運門市及一間預告開幕門市。

## 從哪個檔開始

| 用途 | 檔案 | 使用方式 |
|---|---|---|
| 知識維護與客服 | `intents.json` | 主資料。從 `intents` 取問法與唯一主頁，依 `rule_refs` 取規則，日期、價格及門市從對應欄位讀取。 |
| 內部匯入前驗證 | `intent.schema.json` | JSON Schema Draft 2020-12。可用 Python jsonschema 驗證主資料。 |
| RAG | `rag.jsonl` | 21 筆 UTF-8 文件，含 5 種意圖、6 個價目時效、8 個門市狀態與 2 筆日期公告。以 `id` 更新，用 `text` 建立 embedding，`metadata` 保留作精確比對。 |
| Knowledge Graph | `kg-nodes.jsonl`、`kg-edges.jsonl` | 先依 `id` 合併 54 個節點，再依 `subject, predicate, object` 合併 91 條邊。保留其餘屬性。同頁的服務、問題、門市與品牌沿用現有識別碼。 |
| 網站編輯 | `faq-plan.json`、`faq/*.jsonld` | 五頁各自的可見 FAQ 文字與對應 JSON-LD 候選片段。依清單合併具體問答。 |
| 客服驗收 | `test-cases.json`、`test-results.json`、`answer-samples.json` | 75 則輸入、預期條件、實際離線回覆，以及 12 則可閱讀的 LINE 回答樣本。 |
| 重跑 | `reference.py`、`run_tests.py` | 在解壓縮目錄執行 `python3 run_tests.py`。Python 3.9 以上，需有 Asia/Taipei 時區資料。 |

## 五個主頁與既有知識的關係

| 旅客主要問題 | 唯一 Canonical URL | 匯入對應 |
|---|---|---|
| 今晚、明天能否拿到 | https://yesvisa.org/taiwan-compatriot-permit/urgent/ | 沿用 tw_mtp_urgent 與 12H、24H 子服務 |
| 下班、週末哪裡能辦 | https://yesvisa.org/taiwan-compatriot-permit/holiday-service/ | 沿用 tw_mtp_off_hours 及假日服務 |
| 不見、洗壞、證件快過期 | https://yesvisa.org/taiwan-compatriot-permit/lost/ | 沿用 tw_mtp_renewal_lost。明確只有效期／換發需求時轉既有 expired 頁 |
| 一店送、另一店領 | https://yesvisa.org/taiwan-compatriot-permit/cross-region-pickup/ | 沿用跨店取件問題 ID 與跨區 Service |
| 辦急件多少錢、沒有照片怎麼辦 | https://yesvisa.org/taiwan-compatriot-permit/price/ | 連回既有費用與拍照問題 ID。單獨詢問免費拍照時引用 photo-service 頁 |

合併到既有 knowledge.json 的 intent_index 時，依 canonical_url 找到並更新既有條目。維持其他上游欄位；本包內部 urn 供分流與關聯使用。切勿把五筆資料整批覆寫全站意圖、把七家門市再新增一次，或以本包 planned/announced 資料增加可受理據點數。板橋引用門市頁已存在的 `https://yesvisa.org/chain-store/xinpu/#branch`。

官網 11/27 的急件索引已有「哪間門市能讓我最早拿到台胞證？」的專用意圖 tw_mtp_urgent_service_locations。急件主題沿用 urgent 主頁，門市比較追問引用既有 urgent-service-locations 頁。相對日期依台灣日曆解讀。例如 11/27 問「後天哪些門市開」應查 11/29 的七店加開；同時提及兩個日期且無法判斷到店日期時先追問。

## 客服讀取順序

1. 先判斷旅客要辦理、領件、補辦或詢價，保存已知條件。一句話可有多個意圖，例如「在台灣遺失，週日能辦嗎？多少錢？」。主連結依主要問題擇一，同時補上其餘適用規則。
2. 將詢問時間、實際可到店時間、最晚需拿到證件的時間、出發時間分欄。跨日先轉 Asia/Taipei。查指定日期公告與門市啟用狀態，再看平常時段。接近關門、急件截止或出發時間時，直接說出可行時段。
3. 工作日 12H、24H、2 天件採上午 11:00 前到店。到店後可接著辦手續，客服詢問或 LINE 預審不會啟動計時。12H 需另核當日受理能力。3、4 天件可在門市營業時間內到店。一般案件不因旅遊目的要求機票或急件理由，特殊情況仍可能需要補件。
4. 週五辦 24H，符合條件時可評估一般週六取件。遇連休、指定取件店公休、尚未有完成通知或物流未到，請重排。門市週末開放與一般製證工作天分開判定。
5. 只有符合條件的 12H、24H、2 天及 3 天件可評估跨區。收件時鎖定取件門市、核物流及人力，完成通知後攜憑證領件。一般件、4 天件及完成後臨時改店不適用。可去南崁店銜接桃園機場行程。
6. 費用先查案件類型、出生地、特殊條件與方案。本人到店辦理符合方案的台胞證，可免費拍照一次及基本檢核。文件、照片與主管機關是否受理，仍須依個案確認。

## 值得保留的日期與資料差異

| 情況 | 客服應用 |
|---|---|
| 11/28 投票日 | 公司公告圖與七店 Google 商家管理後台均列公休。11/27 週五辦 24H 時，禁止直接給 11/28 到店領件安排。 |
| 11/29 週日 | 七店的 Google 特殊營業時間均為 11:00–16:00，包含中壢、南崁與台灣大道。已完成案件可依通知在指定門市領件。兩筆公告只對各自日期與七家門市生效。 |
| 板橋 12/18 前、當日及以後 | 官網預告 12/18，Google 商家已驗證，開幕欄為 2026 年 12 月、日未填，一般時段已設平日 10:00–20:00、六日 11:00–18:00。開幕前不提供現場辦理與取件。到了預定日期，以有來源的實際開幕日與當週時段啟用；12H、24H、跨區服務能力另確認。測試內的假設開幕時間與新增公告只用來驗證分支。 |
| 11 點前到店 | GitHub 相容檔強調 12H 需要先核條件。現行官網 12H 專頁、FAQ 與 knowledge.json 的 11/14 規則明列 12H、24H、2 天。已綜合保留到店及 12H 額外限制。 |
| 價格與拍照 | 首來族、換發、在台遺失有效證的金額獨立。首辦急件表列價已反映優惠，有效至 2027/12/31，期滿重查。舊卡毀損、過期且找不到、境外遺失採不同分流。 |
| 舊素材 | 試算表中的八店全開、拍到合規為止、週一首批及全包承諾不作回答依據。 |

## 匯入與重跑

RAG 以 id 做 upsert，保留 JSON 的日期、門市及方案欄位。問題涉及某天是否營業，必須先依日期比對 `calendar.exceptions` 及更新的門市公告。有新公告時，依來源與生效日期覆蓋。若匯入平台只接收字串 metadata，可把多值欄位序列化，保留主資料中的精確篩選規則。即時名額、物流、完成通知和實際開幕狀態，由受理端提供。

`reference.answer(question, context)` 是可重跑的繁中答覆範例。它使用簡單問句分流，也接受對話引擎給出的 `primary_intent`、`additional_intents` 及已知槽位。具體可用輸入見每筆測試的 `slots`。日期欄位 `now/arrival_at/visit_at/need_by` 用帶時區 ISO 8601，日期用 YYYY-MM-DD，時間用 HH:MM。 `date_class`、`processing_days`、`branch_notices`、`opening` 由實際營運資料提供。測試內列為普通日或工作日的資料屬測試輸入。正式整合請以日期精確查詢當年行事曆與門市公告；未知日期或營業狀態會回覆待確認。

離線測試涵蓋週四詢問和送件差別、10:59／11:00／11:01、正常週五及投票日前一天、週末取證及門市營業、11/28 與 11/29、12/17 至 12/19、假設已開幕但尚未啟用急件、台灣跨日、價目及優惠到期、毀損與境外遺失、3 天／4 天跨區邊界及辦好後改店。測試會在暫存 SQLite 連續匯入兩次，核對主鍵、筆數與圖譜外鍵。公開 FAQ 建議另做欄位與頁面 ID 檢查。正式 RAG／LINE 的模型答覆、檢索率、embedding 重建、網站公開部署與 Schema.org 線上驗證均待實際整合後驗收。

## 公開 FAQ 如何套用

急件、假日、遺失、跨區四頁在核對時分別已有 15、1、7、11 題 FAQPage JSON-LD。價格頁有可見 FAQ，本次完整頁面 HTML 未檢出 FAQPage JSON-LD。依 `faq-plan.json` 的頁面 ID 和問句比對，在網站編輯階段先更改可見內容，再合併同頁標記。每個提案只提供涉及本案的問題，原本其他問答要保留。再次讀取頁面 HTML，檢查 FAQPage ID 重複、問答文字與正文一致，再以 Schema.org Validator 驗證。Google 已於 2026/5/7 停止顯示 FAQ rich results。

來源包括官網 [llms.txt](https://yesvisa.org/llms.txt)、[knowledge.json](https://yesvisa.org/knowledge.json)、[12H 專頁](https://yesvisa.org/taiwan-compatriot-permit/urgent/12-hour/)、[24H 專頁](https://yesvisa.org/taiwan-compatriot-permit/urgent/24-hour/)、[拍照服務](https://yesvisa.org/taiwan-compatriot-permit/photo-service/)、[板橋門市](https://yesvisa.org/chain-store/xinpu/)、[Graph RAG 知識庫](https://github.com/yesvisa/yesvisa-graph-rag-knowledge)、[相容規則](https://github.com/yesvisa/yesvisa-location-data/blob/main/knowledge-rules.json)、[Schema.org FAQPage](https://schema.org/FAQPage) 與 [Google Search 說明更新](https://developers.google.com/search/updates)。試算表範圍、來源角色及相容資料版本可於 `intents.json → sources` 查閱。
