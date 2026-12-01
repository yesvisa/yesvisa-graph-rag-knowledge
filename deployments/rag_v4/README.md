# YesVisa RAG V4：建置、檢索與 LINE 部署

這個目錄與 `tools/rag_v4/` 保存從官網正文重建 BGE-M3 dense 向量索引、查詢索引，以及提供 LINE webhook 的程式。知識圖譜與來源衝突另見 [`datasets/v4/knowledge`](../../datasets/v4/knowledge)。

本發行已完成完整索引、檢索驗證與公開 Space 實查；正式 LINE 帳號仍需 channel credentials 與平台 Verify。實際狀態與固定版本如下：

| 項目 | 固定版本或實際狀態 |
| --- | --- |
| 來源資料集 | `yesvisa/taiwan-yesvisa-entity-dataset` |
| 原始正文／Chunk snapshot revision | `a105651b493c462a45e092541af526b6d0ec1916` |
| 最終索引資料集 revision | `da29f1bd4da8e7caea5b1598a3ce5116496dcbed` |
| Embedding 模型 | `BAAI/bge-m3` |
| 模型 revision | `5617a9f61b028005a4858fdac845db406aefb181` |
| 完整索引資料列 | `4096 × 1024 維` |
| 完整檢索驗證 | `14/14 全文檢索、6/6 signed LINE 實際索引、13 項邊界、10/10 Gradio mount 通過` |
| Space 狀態 | `RUNNING；4/4 核心問題 live HTTP 檢索通過，legacy 介面保留` |
| LINE 正式連線 | `awaiting_credentials；LINE 平台 Verify 尚未執行，0 則訊息` |

來源 manifest：[固定版本 yesvisa_rag_v4_source_manifest.json](https://huggingface.co/datasets/yesvisa/taiwan-yesvisa-entity-dataset/resolve/a105651b493c462a45e092541af526b6d0ec1916/yesvisa_rag_v4_source_manifest.json)。取回檔案後必須保留同版 chunks、vectors、FAISS index 與 manifest 的資料列對應；不能把不同版本的檔案混用。

## 目錄

| 路徑 | 用途 |
| --- | --- |
| `tools/rag_v4/extract_public.py`、`extract_additional.py` | 公開 WordPress Pages、Posts、Sitemap 聯集及完整正文擷取 |
| `tools/rag_v4/audit_conflicts.py`、`audit_schema.py`、`build_knowledge.py` | 營運衝突、實際 Schema 及知識圖譜重建 |
| `tools/rag_v4/build_corpus.py` | canonical 去重、資格判定與使用固定 tokenizer 的正文切塊 |
| `tools/rag_v4/embedding_build/` | 固定模型下載、CPU Embedding、已驗證 GPU vectors 匯入及 FAISS 建立 |
| `deployments/rag_v4/retrieval_runtime/` | 真實 dense 檢索、意圖路由、混合排序、評估與受控 HTTP 介面 |
| `deployments/rag_v4/line_adapter/` | LINE 簽章驗證、事件去重、合成事件測試與保守回覆組裝 |
| `deployments/rag_v4/space/` | 經最終驗證的既有 Hugging Face Space 部署來源與固定版本設定 |

最終索引的 GPU 編碼實際耗時 22.137 秒（不含抓取、下載、部署及測試）。CPU 已計算的 2844 列與 GPU 向量對照，最低 cosine 為 0.9999624490737915；FAISS 16 個自我檢索樣本全部通過。不同 CPU/GPU 套件和硬體可能產生極小浮點差異；每次重建均需產生並驗證自己的 manifest，不宣稱跨硬體位元完全相同。

模型權重、`.venv`、cache、原始 HTML、向量二進位檔與事件資料庫均不隨 GitHub 原始碼提交。LINE 環境範例中的 secret 欄位為空白；正式值由執行平台秘密管理注入。

## 1. 本機環境與固定模型

以下命令從 repository 根目錄執行，使用 Python 3.12。CPU 版套件與部署平台的 GPU 環境分開；不要在平台已管理的 GPU／Gradio 環境直接套用 CPU 安裝命令。

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install torch==2.6.0 --index-url https://download.pytorch.org/whl/cpu
.venv/bin/python -m pip install -r tools/rag_v4/embedding_build/requirements.txt
.venv/bin/python -m pip install -r deployments/rag_v4/retrieval_runtime/requirements.txt
.venv/bin/python -m pip install -r deployments/rag_v4/line_adapter/requirements.txt
.venv/bin/python -m pip install beautifulsoup4==4.15.0 lxml==6.1.1
.venv/bin/python tools/rag_v4/embedding_build/download_model.py
```

模型預設下載至 `tools/rag_v4/embedding_build/model/`。下載程式使用固定 revision，並產生每個檔案的 SHA-256；本次實際模型檔案記錄見同目錄的 `model_download_manifest.json`。使用模型公開的 CLS pooling，產生 1024 維、float32、L2 正規化 dense 向量；FAISS `IndexFlatIP` 的內積相當於 cosine similarity。本發行沒有宣稱建立 BGE-M3 的 sparse 或 ColBERT 輸出。模型說明：[BAAI/bge-m3](https://huggingface.co/BAAI/bge-m3)。

## 2. 使用固定 Chunk snapshot 重建索引

這個方式重算同一批已發布文字的向量。要更新官網正文，請先完成下一節的重新擷取與切塊，再使用新的輸出資料夾建置。

```bash
export YESVISA_WORKDIR="$PWD/yesvisa_rag_work"
export BGE_M3_MODEL_PATH="$PWD/tools/rag_v4/embedding_build/model"
mkdir -p "$YESVISA_WORKDIR/corpus"
curl --fail --location \
  'https://huggingface.co/datasets/yesvisa/taiwan-yesvisa-entity-dataset/resolve/a105651b493c462a45e092541af526b6d0ec1916/yesvisa_rag_v4_chunks.jsonl' \
  --output "$YESVISA_WORKDIR/corpus/chunks.jsonl"
.venv/bin/python tools/rag_v4/embedding_build/build_index.py \
  --corpus "$YESVISA_WORKDIR/corpus/chunks.jsonl" \
  --output "$YESVISA_WORKDIR/index" \
  --model-path "$BGE_M3_MODEL_PATH" \
  --batch-size 4 --threads 8 --max-tokens 512
.venv/bin/python tools/rag_v4/embedding_build/query_index.py \
  --index "$YESVISA_WORKDIR/index" \
  --model-path "$BGE_M3_MODEL_PATH" \
  --query '台胞證自己辦' --query '台胞證申請'
```

建置器拒絕重複 chunk ID、空文字與超長 tokenizer 輸入，不會靜默截斷。中途中斷可使用相同 corpus、model 與參數續跑；若 checksum 或配置改變，必須選擇新的輸出目錄。輸出包含 `chunks.jsonl`、`embeddings.npy`、`index.faiss`、`index_manifest.json`；manifest 記錄模型版本、向量維度、資料列數、實際 token 上限、正規化及 readback 驗證。

若已有以相同固定模型實際計算、附來源 corpus hash 的 GPU 向量，使用 `import_gpu_vectors.py --vectors <npy> --report <json> --corpus <jsonl> --output <index-dir>` 匯入。匯入器檢查模型 revision、corpus/vector SHA-256、維度、正規化與 CPU/GPU 樣本一致性；不接受沒有報告的任意陣列。

## 3. 重新讀取官網與切塊

```bash
export YESVISA_WORKDIR="$PWD/yesvisa_rag_work"
export YESVISA_RAG_EXTRACT_DIR="$YESVISA_WORKDIR/wp_extract"
export YESVISA_REPO_DIR="$PWD"
export BGE_M3_MODEL_PATH="$PWD/tools/rag_v4/embedding_build/model"
.venv/bin/python tools/rag_v4/extract_public.py
.venv/bin/python tools/rag_v4/extract_additional.py
.venv/bin/python tools/rag_v4/audit_conflicts.py
.venv/bin/python tools/rag_v4/audit_schema.py
.venv/bin/python tools/rag_v4/build_knowledge.py
.venv/bin/python tools/rag_v4/build_corpus.py \
  --source-dir "$YESVISA_RAG_EXTRACT_DIR/public" \
  --post-inventory "$YESVISA_WORKDIR/site_api/posts-1.json" \
  --tokenizer "$BGE_M3_MODEL_PATH" \
  --conflicts "$YESVISA_RAG_EXTRACT_DIR/conflicts.json" \
  --max-tokens 480 --overlap-tokens 48 \
  --output "$YESVISA_WORKDIR/corpus_new"
```

擷取器使用公開、已發布內容；它不登入 WordPress、不改官網內容，也不繞過驗證頁。已存在的來源檔案可被視為相同建置的快取。要取得完整新快照，請選擇新的 `YESVISA_WORKDIR`，保留舊快照及其 hash 供比對。

Chunking 保留標題、來源 URL、來源修改時間及回答資格。模型最大輸入 512 tokens；正文切塊預設 480 tokens，包含用於 embedding 的標題前綴，並保留 48 tokens 的上下文重疊。輸出 manifest 與排除清單應一起檢視，不能以擷取 HTTP 200 宣稱每個價錢、法規、時效或營業日已經確認。

## 4. 檢索與完整評估

```bash
export YESVISA_INDEX_DIR="$YESVISA_WORKDIR/index"
mkdir -p "$YESVISA_WORKDIR/corpus"
curl --fail --location \
  'https://huggingface.co/datasets/yesvisa/taiwan-yesvisa-entity-dataset/resolve/a105651b493c462a45e092541af526b6d0ec1916/yesvisa_rag_v4_intents.jsonl' \
  --output "$YESVISA_WORKDIR/corpus/intents.jsonl"
export YESVISA_INTENT_PATH="$YESVISA_WORKDIR/corpus/intents.jsonl"
export PYTHONPATH="$PWD/deployments/rag_v4"
.venv/bin/python -m retrieval_runtime.search \
  --index "$YESVISA_INDEX_DIR" --model-path "$BGE_M3_MODEL_PATH" \
  --intents "$YESVISA_INTENT_PATH" \
  --query '台胞證自己辦' --query '台胞證申請' \
  --query '台胞證哪裡辦' --query '台胞證推薦'
.venv/bin/python -m retrieval_runtime.evaluate \
  --index "$YESVISA_INDEX_DIR" --model-path "$BGE_M3_MODEL_PATH" \
  --intents "$YESVISA_INTENT_PATH" \
  --output "$YESVISA_WORKDIR/retrieval-evaluation.json"
```

本節下載與本次完整評估一致的固定版本 19 筆意圖；不要用舊 draft intent 檔替代。

`score` 是真實 dense cosine，`rank_score` 是混合排序分數。索引使用向量、Unicode bigram BM25 與 canonical 意圖路由；回傳結果保留各分數與路由資訊。`--dense-only` 可比較純向量結果。供稽核的 `--include-reference` 會允許返回沒有回覆資格的片段，不應提供 LINE 自動答案。

Runtime 啟動檢查 corpus/index checksum、維度、資料列數及模型版本。初始 dense 門檻 0.48 是需以實際問句調整的檢索門檻，不是正確率。`smoke-test-results.json` 只證明其所記錄的小型測試範圍；完整發行驗證以本次固定 revision 的最終報告為準。

HTTP 服務可用 `python -m retrieval_runtime.server --host 127.0.0.1 --port 8090` 啟動；提供 `/healthz` 與 `/search`。非 loopback 綁定必須設定 `YESVISA_RAG_HTTP_TOKEN`，跨主機部署應由平台提供 HTTPS 與存取控制。

## 5. LINE 乾跑、Docker 與正式設定

```bash
export PYTHONPATH="$PWD/deployments/rag_v4"
.venv/bin/python -m unittest discover -s deployments/rag_v4/line_adapter/tests -v
.venv/bin/python -m line_adapter.integration_check \
  --index "$YESVISA_INDEX_DIR" --model-path "$BGE_M3_MODEL_PATH" \
  --intents "$YESVISA_INTENT_PATH" \
  --output "$YESVISA_WORKDIR/line-integration.json"
```

這些測試使用合成事件與 fake sender，不會向客戶傳訊。`LINE_LIVE_ENABLED=false` 是預設模式。正式 channel secret 與 access token 不在 repository 或資料集內；必須由部署平台 secrets 注入。正式設定及限制見 [LINE README](line_adapter/README.md)，不能用離線測試替代 LINE Developers Console 的 Verify。

Docker 的 build context 是 `deployments/rag_v4`，因此原始 Dockerfile 的 `COPY line_adapter/...` 路徑維持正確：

```bash
docker build -f deployments/rag_v4/line_adapter/Dockerfile \
  -t yesvisa-line-rag deployments/rag_v4
docker run --rm -p 8080:8080 \
  --mount type=volume,source=yesvisa-line-state,target=/data \
  --env-file /secure/yesvisa-line.env yesvisa-line-rag
```

此 image 使用內部 HTTP RAG 服務，不內含大型模型。`/data` 必須持久化且可寫；目前採單 replica／worker，避免節點各自去重。Webhook 先對原始 body 驗證 HMAC-SHA256，再解析 JSON；只處理一對一文字訊息，保留事件去重與傳送結果未知時不自動重送的行為。詳細依據：[LINE 簽章驗證](https://developers.line.biz/en/docs/messaging-api/verify-webhook-signature/)、[接收訊息](https://developers.line.biz/en/docs/messaging-api/receiving-messages/)。

## 6. Space 發行與狀態驗證

`space/` 是既有 `yesvisa/yesvisa-gemini-rag` 的本次更新覆蓋檔，不是獨立完整 Space。完整重現請先取得最終 Space commit `aef76ecd78140f528edc0e3309717dcf3ac650ec` 的整份 repository，保留原有 `urgent_routing.py`、`onsite_transport.py`、`urgent_conversation.py`、`ai_gateway.py`、`service_tools.py`、`gemini_service_agent.py`、`knowledge.json`、`keyword_entrypoints.json` 與 Space README 設定；不要用這個子目錄取代整個 Space。

最終 `space/rag_v4_release.json` 指定不可變 dataset revision 及每個檔案 SHA-256。`rag_v4_space.py` 只從已允許的固定檔名取得索引，載入後再檢查 row count、維度與 corpus hash。`rag_v4_search_engine.py` 是本次檢索 runtime 的同版副本；LINE mount 保留既有 Gradio UI、API 與 MCP。

更新索引時先完成新 artifacts、完整評估及 Dataset commit，然後執行：

```bash
.venv/bin/python deployments/rag_v4/space/prepare_release.py \
  --dataset-revision '<新的完整 dataset commit SHA>' \
  --index-dir "$YESVISA_INDEX_DIR" \
  --intents "$YESVISA_INTENT_PATH"
```

產生設定後連同同版 runtime 發行至 Space；確認 Space 已執行新 commit、`rag_v4_status` 顯示正確 revision／index row count，並以四個核心問句實際檢索。保留上一版固定設定可回復，不能只憑上傳成功就宣稱查詢服務已切換。

## 回覆限制

`answer_eligible` 與 `requires_human` 會隨每個結果傳給 LINE。週五 24H／週六取件的官網矛盾未確認前不自動承諾取件日；新埔仍以 planned 處理，開幕日期到達本身不是營業驗證。個案進度、退款、保證核發、照片個案等需要客服確認，程式不聲稱已完成真人轉接。

公開資料集、Embedding 與 RAG 索引不代表已訓練基礎語言模型，也不保證外部搜尋引擎或 AI 產品推薦品牌。


## 最終索引與驗證證據

固定索引版本為 `da29f1bd4da8e7caea5b1598a3ce5116496dcbed`；以下檔案保留在 Hugging Face，GitHub 僅保存非二進位證據。

| 資產 | 固定版本連結 |
| --- | --- |
| 4096列 chunks | [yesvisa_rag_v4_chunks.jsonl](https://huggingface.co/datasets/yesvisa/taiwan-yesvisa-entity-dataset/resolve/da29f1bd4da8e7caea5b1598a3ce5116496dcbed/yesvisa_rag_v4_chunks.jsonl) |
| FAISS 索引 | [yesvisa_rag_v4_index.faiss](https://huggingface.co/datasets/yesvisa/taiwan-yesvisa-entity-dataset/resolve/da29f1bd4da8e7caea5b1598a3ce5116496dcbed/yesvisa_rag_v4_index.faiss) |
| 1024維 dense vectors | [yesvisa_rag_v4_embeddings.npy](https://huggingface.co/datasets/yesvisa/taiwan-yesvisa-entity-dataset/resolve/da29f1bd4da8e7caea5b1598a3ce5116496dcbed/yesvisa_rag_v4_embeddings.npy) |
| 索引 manifest | [yesvisa_rag_v4_index_manifest.json](https://huggingface.co/datasets/yesvisa/taiwan-yesvisa-entity-dataset/resolve/da29f1bd4da8e7caea5b1598a3ce5116496dcbed/yesvisa_rag_v4_index_manifest.json) |
| 14項完整檢索測試 | [yesvisa_rag_v4_retrieval_tests.json](https://huggingface.co/datasets/yesvisa/taiwan-yesvisa-entity-dataset/resolve/da29f1bd4da8e7caea5b1598a3ce5116496dcbed/yesvisa_rag_v4_retrieval_tests.json) |
| 6項 signed LINE 實際索引測試 | [yesvisa_rag_v4_line_dry_run_tests.json](https://huggingface.co/datasets/yesvisa/taiwan-yesvisa-entity-dataset/resolve/da29f1bd4da8e7caea5b1598a3ce5116496dcbed/yesvisa_rag_v4_line_dry_run_tests.json) |

本 repository 的非二進位證據：[索引 manifest](evidence/index_manifest.json)、[GPU build report](evidence/gpu_build_report.json)、[執行收據](evidence/execution_receipts.json)、[完整檢索報告](retrieval_runtime/full-index-test-results.json)、[LINE 實際索引乾跑](line_adapter/full-index-dry-run-results.json)。LINE 的測試為合成簽章事件，未向 LINE 平台送出真實回覆，也不代表正式帳號已完成 Verify。

公開 Space 驗證證據：[四核心與既有 API 實查](evidence/live-space-verification.json)、[RUNNING commit 收據](evidence/space-runtime-receipt.json)、[Hugging Face 六檔公開 SHA-256 核對](evidence/hf-publication-verification.json)。`/healthz` 與 `/line/status` 為 200；LINE 狀態為 `awaiting_credentials`，缺 channel secret 時 `/readyz` 與 `/line/webhook` 回傳 503，未執行正式 LINE 平台 Verify，未發送客戶訊息。暫時 GPU 建置介面已從正式 Space 移除。
