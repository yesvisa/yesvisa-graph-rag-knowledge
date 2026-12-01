# YesVisa LINE RAG Adapter

已完成可執行的 LINE webhook 與離線驗證。本套件的「程式已建立」和「LINE 正式帳號已上線」是兩個不同狀態；未完成正式帳號 webhook 驗證前，請以 `live_connected: false` 記錄。

## 已完成的功能

- `POST /line/webhook`：先以 channel secret 對原始 request body 做 HMAC-SHA256 驗證，再解析 JSON。
- 正確接受 LINE 的 `events: []` webhook URL 驗證請求。
- 以 `webhookEventId` 的雜湊做 SQLite 持久化去重。只記錄雜湊、狀態與時間；不儲存客戶訊息、LINE user ID、reply token 或金鑰。
- 只處理一對一文字訊息；不回覆 standby、群組或圖片事件。
- 只引用檢索器明確標記 `answer_eligible: true` 的 YesVisa HTTPS 官網內容，附原始網址。回覆是原文節錄，不使用語言模型自行補充事實。
- 個案進度、退款、要求保證、照片個案等問題請客服確認，且不聲稱已完成轉接。
- 週五辦理 24 小時／一天急件或週五送件週六取件，因官網來源仍有衝突而請客服確認。
- 未開幕門市不得用來回覆「今天去哪裡辦」；可以回覆明確詢問開幕日期的問題。
- 預設 `LINE_LIVE_ENABLED=false`，可完整驗證簽章、檢索及回覆組裝，而不傳送任何 LINE 訊息。
- 傳送逾時的結果記為 `delivery_unknown`，不自動重送。檢索失敗回傳 503 並允許平台重送事件後重試。

## 檢索介面

可選擇本地 Python callable，或內部 HTTP 檢索服務。

本地介面：

```python
def search(query: str, top_k: int = 3) -> list[dict]:
    return [{
        "id": "stable-chunk-id",
        "text": "完整且保留限制條件的官網文字片段",
        "source_url": "https://yesvisa.org/taiwan-compatriot-permit/",
        "score": 0.81,
        "answer_eligible": True,
        "requires_human": False,
        "operating_status": "operating",
    }]
```

設定 `YESVISA_RAG_CALLABLE=retrieval_runtime.search:search`。可用同步或 async 函式。若函式會載入大型模型，應在服務啟動時預先載入並暖機，避免第一則 LINE 訊息才下載模型。

HTTP 介面：設定 `YESVISA_RAG_URL` 為受控的內部 HTTPS endpoint，接收 `{"query":"…","top_k":3}`，回傳陣列或 `{"hits":[…]}` / `{"results":[…]}`。只有選定此模式才會將訊息文字送往該 endpoint；應使用自有檢索服務。

`answer_eligible` 必須明確為 `true` 才可產生資訊回覆。這是資料品質門檻：爬取成功不等於事實已確認；過時、衝突、摘要截斷、未審查價格或不可引用的片段應維持 false。`score` 尺度由檢索器定義，`RAG_MIN_SCORE` 必須配合實際檢索評估設定，不能直接假設相似度數值代表正確率。

## 本機啟動

在包含 `line_adapter/` 與 `retrieval_runtime/` 的專案根目錄：

```bash
python -m pip install -r line_adapter/requirements.txt
python -m unittest discover -s line_adapter/tests -v
uvicorn line_adapter.app:app --host 0.0.0.0 --port 8080 --workers 1 --no-access-log
```

依 `.env.example` 的**變數名稱**，在執行環境設定值；此程式不會自行讀入 `.env`。正式 channel secret / access token 應由部署平台 secret manager 注入，不能提交 Git、貼入聊天或放進公開資料集。乾跑測試可使用合成 secret；正式平台驗證必須使用對應 channel 的 secret。

`GET /healthz` 回傳程序狀態與模式。`GET /readyz` 檢查 channel secret 與檢索介面已設定；它不是向量品質評估或 LINE 平台驗證的替代品。

## Docker

此 Docker image 以 HTTP 檢索服務模式使用，不內含大型 embedding 模型：

```bash
docker build -f line_adapter/Dockerfile -t yesvisa-line-rag .
docker run --rm -p 8080:8080 --mount type=volume,source=yesvisa-line-state,target=/data --env-file /secure/yesvisa-line.env yesvisa-line-rag
```

`/secure/yesvisa-line.env` 代表部署時建立的受保護設定檔，不是本套件附帶檔案。容器使用非 root 使用者；正式環境必須確保 `/data` 可寫且持久化。採單一 replica / worker。若要水平擴充，應先將去重資料移至所有節點共用的持久資料庫。

## 正式連接剩餘條件

1. 可長期服務的 HTTPS 部署網址，例如部署後的 `/line/webhook`，以及對應 RAG 索引服務。
2. 對應 LINE Messaging API channel 的 secret、access token，以部署平台環境秘密注入；`LINE_BOT_DESTINATION` 可設定 bot user ID 加強對應驗證。
3. 初次以乾跑模式執行，透過 LINE Developers Console 的 Verify 或 webhook test API 確認 200。
4. 完成測試後設定 `LINE_LIVE_ENABLED=true`，並確認 LINE Official Account 的既有自動回覆規則，避免重複回覆。

本次開始盤點時，GitHub 主資料庫與 location-data 庫均沒有既有 LINE webhook 程式；既有 Hugging Face Space `yesvisa/yesvisa-gemini-rag` 的原始碼也沒有 LINE webhook。本套件新增 `space_mount.py`，可部署為 `yesvisa_line_mount.py`，與 `yesvisa_line_adapter.py` 一起掛在既有 Space。本次已部署 webhook URL 為 `https://yesvisa-yesvisa-gemini-rag.hf.space/line/webhook`，配置狀態端點為 `/line/status`。本次已由公開 `/line/status` 確認 `awaiting_credentials`，向量服務 ready；channel secrets 尚未設定，正式 LINE 平台 Verify 尚未執行，未發送客戶訊息。缺少 secret 的 webhook 回傳 503，保留驗證失敗時拒絕處理的行為。見[公開實查報告](../evidence/live-space-verification.json)。

Gradio 6.31.0 的實際離線 mount 測試 10 項全數通過：原本 UI、config、舊／新 API、舊 API 的 queue 執行、MCP schema、LINE 路由與簽章，以及缺少 secret 時 webhook 回傳 503 而既有 Gradio 仍可服務。正式 LINE 帳號連通仍需注入該 channel 的 secrets 並完成平台 Verify。

## 運行限制

此版本在 webhook request 內等待檢索與 reply，適合先完成小流量端到端驗證。正式高流量前可改成具持久 queue 的非同步工作；LINE 官方建議非同步處理以避免後續請求等待。不要僅把工作放進無持久性的 background task 後就回 200，否則程序中斷會遺失工作。`RAG_TIMEOUT_SECONDS` 預設 8 秒，送出 reply 最長等待 5 秒；不應把長時間建索引或模型下載放進 webhook 路徑。

簽章驗證只證明訊息來自對應 LINE channel，不能證明官網資料中的每項商業條件都正確。答案品質仍由索引的來源驗證與 `answer_eligible` 決定。

## 官方參考

- [Verify webhook signature](https://developers.line.biz/en/docs/messaging-api/verify-webhook-signature/)
- [Receive messages / webhook redelivery](https://developers.line.biz/en/docs/messaging-api/receiving-messages/)
- [Verify webhook URL](https://developers.line.biz/en/docs/messaging-api/verify-webhook-url/)
- [Messaging API reference](https://developers.line.biz/en/reference/messaging-api/)

本套件的測試全部使用合成事件與注入的 fake sender，不會呼叫 LINE 發訊 API。

## 既有 Gradio Space 部署

將 `app.py`（本套件）部署為 `yesvisa_line_adapter.py`，將 `space_mount.py` 部署為 `yesvisa_line_mount.py`。既有 Gradio 程式最後的 `demo.launch(...)` 改成：

```python
from yesvisa_line_mount import launch_with_line
launch_with_line(demo)
```

此 helper 先建立 LINE FastAPI 路由，再用官方 `gr.mount_gradio_app(..., path="/", mcp_server=True, ssr_mode=False)` 掛載原本的 Blocks，保留既有 Gradio URL 與 MCP。檢索共用 `rag_v4_space._get_engine()` 的固定版本、hash 檢查索引。缺少 LINE secrets 時保留原本 Gradio 可用，webhook 回傳 503，不傳送訊息。

此修改已在精確的 Gradio 6.31.0 測試；Space 的 Gradio 版本由平台管理，不應硬裝與其相衝突的舊版 huggingface-hub。
