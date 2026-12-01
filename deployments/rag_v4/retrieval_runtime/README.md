# YesVisa BGE-M3 Retrieval Runtime

此程式載入已實際計算的 BGE-M3 dense vectors 和 FAISS `IndexFlatIP`，每次問題使用同一版模型產生查詢向量，再執行檢索。它不把詞彙索引冒稱為向量索引。

## 輸入與啟動

索引資料夾須包含建置器產生的 `index.faiss`、`chunks.jsonl` 與 `index_manifest.json`。模型固定為 `BAAI/bge-m3`、revision `5617a9f61b028005a4858fdac845db406aefb181`，1024 維 CLS dense embedding，向量正規化後以內積計算 cosine。

程式啟動時檢查 corpus / index SHA256、row count、dimension 和 model revision；缺檔或不一致時直接失敗，避免引用錯誤資料列。

已驗證的環境為 Python 3.12；相依版本列於 `requirements.txt`。使用 CPU 時可先從 PyTorch 官方 CPU wheel index 安裝，再安裝其餘相依：

```bash
python -m pip install torch==2.6.0 --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r retrieval_runtime/requirements.txt
```

```bash
python -m retrieval_runtime.search --index datasets/v4/index --model-path /path/to/bge-m3 --intents "$YESVISA_INTENT_PATH" --query '台胞證自己辦' --query '台胞證推薦'
```

`YESVISA_INTENT_PATH` 請依[部署總說明](../README.md#4-檢索與完整評估)下載固定 dataset revision `a105651b493c462a45e092541af526b6d0ec1916` 的 `yesvisa_rag_v4_intents.jsonl` 後設定；此檔包含本次評估使用的 19 筆意圖。

查詢支援重複 `--query`、`--top-k`、`--output`，以及供稽核的 `--include-reference`。`--dense-only` 可比較純向量結果。

## 排序與回覆資格

混合排序由真實 dense cosine、Unicode bigram BM25 的 reciprocal rank fusion、已知意圖對應 canonical URL 組成。較長且更具體的意圖優先於一般「台胞證代辦」。每次結果保留 `dense_score`、`lexical_score`、`rank_score`、`intent_route`、`route_boost_applied` 及 `retrieval_method`，以便知道是向量還是路由使頁面排在前面。

`score` 永遠是 dense cosine；`rank_score` 是混合排序分數，兩者不能互換。

同一頁內的排序也會降低短導覽、CTA 和未指定城市的地方小節，優先完整的介紹或對應問答。這只調整排名，不提高資料的事實驗證等級；每筆輸出保留 `section_rank_adjustment` 與 `section_rank_reasons`。

預設只從 `answer_eligible:true` 的來源選擇，並排除未開幕門市導流。低於 `YESVISA_MIN_DENSE_SCORE`（初始 0.48）時，結果仍可供稽核，但輸出 `answer_eligible:false` 與 `confidence_status:low_confidence`，客服應請使用者補充或由人工處理。這個數字是可調的檢索門檻，並非答案正確率。正式營運應用真實問句評估後調整。

週五辦理 24 小時／一天急件，或週五送件週六取件，會明確輸出 `requires_human:true`，避免在來源衝突尚未解決前回答承諾。任何來源本身的 `requires_human` 也會保留。

`--include-reference` 會允許回傳未具備答覆資格的資料；不應用在 LINE 自動回覆。

## Python / LINE 整合

環境變數：

| 變數 | 用途 |
| --- | --- |
| `YESVISA_INDEX_DIR` | 已建立索引資料夾 |
| `BGE_M3_MODEL_PATH` | 本機固定 revision 模型資料夾；未指定時可由 Hugging Face 下載固定 revision |
| `YESVISA_INTENT_PATH` | 意圖 JSONL |
| `YESVISA_MIN_DENSE_SCORE` | dense 回覆門檻，預設 0.48 |
| `YESVISA_SEARCH_THREADS` | CPU threads，預設 2 |

```python
from retrieval_runtime.search import search
hits = search('台胞證哪裡辦', top_k=3)
```

LINE adapter 可設定 `YESVISA_RAG_CALLABLE=retrieval_runtime.search:search`。部署時應先呼叫 `get_engine()` 完成模型載入與索引驗證，再接收 LINE 訊息。

## 內部 HTTP 服務

```bash
python -m retrieval_runtime.server --host 127.0.0.1 --port 8090
```

提供 `GET /healthz` 與 `POST /search`，後者 body 為 `{"query":"台胞證自己辦","top_k":3}`。回傳 `{"hits":[…]}`。預設僅 loopback；若綁定其他網路介面，必須設定 `YESVISA_RAG_HTTP_TOKEN`，並在呼叫時使用 Bearer token。LINE adapter 使用同名環境變數即可。正式跨主機使用時需由部署平台提供 HTTPS 和存取控制。

此服務不記錄詢問內容或 Authorization，不提供公開管理／上傳／重建索引端點。更新索引應透過受控建置與部署流程完成。
