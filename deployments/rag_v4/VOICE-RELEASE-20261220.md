# YesVisa 語音 RAG V4 發行候選｜2026-12-20

**狀態：候選原始碼已保存，尚未重算正式向量、發行 Space 或開啟 LINE。** 原 2026-12-01 固定 dataset revision `da29f1bd4da8e7caea5b1598a3ce5116496dcbed` 與正式 Space 保持不變。

## 已處理
- 在既有 19 筆 intent 路由加入官網 49 個獨立語音問法與「哪一家最快」兩個測試問法。保留原 ID、URL 及原服務關聯。52 個承接短句不直接塞入全域 intent 比對。
- 以最長語句優先的既有路由規則檢查 51 個問法；本次規則比對 51/51。這不是 dense retrieval 驗證。
- 新增 `space/voice_tab.py`，由既有 `query_yesvisa(question, context_json)` 處理多輪問答。使用瀏覽器 SpeechRecognition / speechSynthesis（zh-TW），文字核對、停止朗讀及清除對話；不建立獨立答案庫。瀏覽器可能使用第三方語音服務；不傳證件號碼、完整地址或其他敏感資料。
- 本機 Gradio 6.5.1：三個 JavaScript 回呼語法、fake gateway 接續上下文、重置、長度限制、錯誤處理及組件建立測試通過。尚未實測正式 Space 的 Gradio 6.31、真實麥克風或真實 gateway。
- V4 切塊器不再無條件把新埔視為待開幕；僅在最新官網 knowledge.json 的 Node_08 與中文正式門市頁 TravelAgency Schema 同時確認營業，才允許正式門市片段成為候選來源。歷史公告、未驗證英文頁仍保留保守限制。今天或現在能否收件仍須確認。
- 已新增候選版建置程式 `tools/rag_v4/prepare_voice_release.py`。執行時以最新官網公開資料擷取，保留現有 V4 知識圖譜；不執行仍含七店硬編碼的歷史 `build_knowledge.py` 重建器。

## 1. 向量重建與驗收（在有模型與運算環境的授權執行器）
從本候選分支 checkout 後依既有 README 安裝固定依賴及下載固定 BGE-M3 revision。使用全新工作目錄，例如：
```bash
python tools/rag_v4/prepare_voice_release.py \
  --workdir "$PWD/work_voice_20261220" \
  --model-path "$PWD/tools/rag_v4/embedding_build/model" \
  --build
```
不加 `--build` 時只執行新來源擷取及 corpus／路由預檢，不會重算向量。此建置沿用原 CPU 建置器；若需 GPU，須選擇經授權的既有運算方式，不自動建立付費 Jobs 或改硬體。要求：
1. 官網 knowledge.json 的 8 個門市、19 個 Service ID、19 題語音 FAQ、49/52 問句資料完整，與已保存 V4 refs 對應；51/51 靜態意圖測試。
2. 19 題在新 corpus 可定位，Node_08 中文門市正文與 Schema 證據一致。任何缺頁停止。
3. 原 BGE-M3 固定版本、1024 維、正規化、chunk/vector 順序、FAISS readback、檔案 hash 及原有完整檢索測試通過。
4. 用實際新索引另外測試短問句、哪家最快/便宜/評價、附近、週五取件、板南線直達、第三方平台界線；保留逐題結果。只靠路由測試不得宣告檢索通過。
5. 資料集發行需寫入授權。以新 commit 發行完整配套 chunks、vectors、index、manifest、intents 與測試證據，保留舊 revision。用既有 prepare_release.py 產生新固定 release config；不將不同 revision 混用。發行前人工確認 corpus 內容、詞條和服務限制。

## 2. 語音對話與 Space 切換
- 以**目前實際完整 Space 原始碼**為 base，僅套用本候選增量（不能把 GitHub overlay 當成完整 Space）。現行 Space 還有 ai_gateway.py、urgent_conversation.py、onsite_transport.py、service_tools.py 等檔案。保留既有 API、LINE mount、模型配置、秘密。
- 既有文字 gateway 的本地 knowledge.json 及地點路由也須按現行官網驗證並更新，不能假定已重算向量就等於多輪引擎已同步。特別注意舊版只允許台北雙店的捷運 route；以新埔正式營業與直達路線資料重新測試。
- 在候選 Space 測試實際麥克風允許/拒絕、無支援瀏覽器文字退回、zh-TW 辨識、朗讀、重置、短句上下文、急件條件與資料新鮮度。使用者核對文字後才送出。
- 只有確認新索引固定 revision、資料列數、各檔 hash、實際 dense 檢索、對話及瀏覽器測試通過，才切換正式 Space。若出現錯誤回到原固定 revision，不變更既有門市資料。

## 3. LINE 接入：先乾跑，後開通
- 正式 webhook：`https://yesvisa-yesvisa-gemini-rag.hf.space/line/webhook`；狀態：`/line/status`。既有 adapter 保留簽章、去重、合成測試、來源 eligibility 與禁止未確認急件保證的保護。
- 在 Space Settings 的 Secrets 中由帳號持有人設定 `LINE_CHANNEL_SECRET`、`LINE_CHANNEL_ACCESS_TOKEN`（視需求設定 `LINE_BOT_DESTINATION`）。不得將值貼入聊天、提交 GitHub 或公開 Dataset。初始 `LINE_LIVE_ENABLED=false`。
- 執行原 signed LINE dry-run 及協議測試（既有 README），使用新索引實際查詢。核對狀態 ready、LINE Developers Console 設定 webhook URL 並執行 Verify，確認不與其他自動回覆重疊。留存實測證據。
- 原 adapter 僅支援一對一文字及向量節錄，未包含多輪語音音訊事件或本次對話狀態接續功能。若要 LINE 也使用相同收斂問答，需額外整合 gateway 的安全短期上下文、逐位旅客隔離、過期與清除規則，以及離線／簽章／重送測試；不以瀏覽器語音候選介面冒充 LINE 語音部署。
- 通過正式 Verify 並取得帳號持有人核准後，才將 live 設為 true，先用自有測試帳號驗證一對一回覆。未完成前不向客戶送訊息。

## 尚需的授權
目前連線 Hugging Face OAuth 提供 read-repos、jobs，沒有 repository write 權限。未啟動付費運算、未將正式 Space / Dataset 修改、未設定 LINE secrets，也沒有向真實旅客發送訊息。
