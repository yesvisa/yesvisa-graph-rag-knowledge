# 新中旅快簽｜Dataset 修正與 V4 正式資料入口發布紀錄

日期：**2026-12-03，台北時間**。

**正式網站與 Hugging Face 已發布並完成回讀。** Google Search Console 的「驗證修正」已送出並接受，目前狀態為「已開始」，開始日期為 2026-12-03；尚未取得整批驗證通過結果。本報告及 [V4 metadata](../../datasets/v4/metadata/dataset.jsonld) 供 GitHub 同批提交、版本留存與後續比對。

## 改了哪些地方

| 位置 | 本次變更 | 公開結果 |
|---|---|---|
| [台北捷運台胞證路由頁](https://yesvisa.org/taipei-metro-taiwan-compatriot-permit-routing/)；WordPress 17096 | 修正兩筆歷史 Dataset 的四個 `spatialCoverage.@type`，由 `City`／`AdministrativeArea` 改為明確的 `Place`。 | 公開網址測試辨識 3 個有效 Dataset，0 處警告。 |
| [AI 資料入口](https://yesvisa.org/ai/)；WordPress 15992 | 在既有結論段後加入 V4 可見說明、固定版本下載連結及相符的 Dataset JSON-LD。原有 28 題 FAQ 保留。 | 公開網址測試辨識 1 個有效 Dataset，僅餘 1 處選填 license 提示。 |
| [Hugging Face Dataset](https://huggingface.co/datasets/yesvisa/taiwan-yesvisa-entity-dataset) | README 補上正式 V4 資料入口；新增 `yesvisa_rag_v4_dataset.jsonld`。 | 提交後回讀，metadata 與官網正式輸出的 JSON 一致。 |
| GitHub 本批檔案 | 保存本報告與 `datasets/v4/metadata/dataset.jsonld`。 | 作為相同發布內容的版本紀錄；提交識別以本檔所屬 commit 為準。 |

## 一、精確修正兩筆既有 Dataset

這次 12 月 2 日通知涉及的兩筆資料都屬於新中旅快簽。其完整 ID 保留如下：

- `https://yesvisa.org/taipei-metro-taiwan-compatriot-permit-routing/#agent-training-dataset-v2`
- `https://yesvisa.org/taipei-metro-taiwan-compatriot-permit-routing/#knowledge-graph`

兩筆原有的地理涵蓋欄位，均改成：

```json
"spatialCoverage": [
  {
    "@type": "Place",
    "name": "台北市"
  },
  {
    "@type": "Place",
    "name": "新北市捷運服務範圍"
  }
]
```

這是原欄位的替換，共四個型別值改動。原名稱、版本、日期、下載位置、其他圖譜節點及所有原有 ID 均保留；同頁 V3 的 `#dataset` 也維持原樣。

`City` 與 `AdministrativeArea` 在 Schema.org 本來就是 `Place` 的子類。本次修正處理的是 Google 對這兩筆 Dataset 的實際驗證結果，不能據此宣稱這兩種型別在所有 Schema 中無效。參考：[Google Dataset 文件](https://developers.google.com/search/docs/appearance/structured-data/dataset)、[City](https://schema.org/City)、[AdministrativeArea](https://schema.org/AdministrativeArea)。

## 二、以已存在的全站 V4 作為現行入口

本次正式發布的新 Dataset ID 為：

```text
https://yesvisa.org/ai/#rag-v4-dataset
```

它描述現有全站 RAG V4，並沿用品牌 `https://yesvisa.org/#organization`。原有 Organization、門市、Service 與歷史 Dataset ID 全數保留。Metro V2 訓練、舊捷運知識圖譜、Metro V3 路由與全站 RAG V4 的資料範圍不同，因此各自維持其身分與版本。

| V4 項目 | 沿用的既有建置證據 |
|---|---|
| 建置日期 | 2026-12-01 |
| 公開來源 | 287 筆 |
| 納入文件 | 259 份 |
| 檢索片段 | 4,096 段 |
| 向量與索引 | BGE-M3、1,024 維、FAISS IndexFlatIP |
| 固定發行 revision | `da29f1bd4da8e7caea5b1598a3ce5116496dcbed` |

四個下載檔為 `yesvisa_rag_v4_chunks.jsonl`、`yesvisa_rag_v4_intents.jsonl`、`yesvisa_rag_v4_index.faiss`、`yesvisa_rag_v4_index_manifest.json`。官網可見連結與 metadata 均使用上述固定發行 revision，維持語料、意圖與索引的對應。

本次新增的是正式資料說明與入口，沒有重新產生向量或變更原索引。原始 `observed-schema.jsonld` 保留 12 月 1 日觀察證據：169 個頂層節點、0 個 Dataset；該歷史快照未被覆寫。

既有建置來源：[發行設定](https://github.com/yesvisa/yesvisa-graph-rag-knowledge/blob/main/deployments/rag_v4/space/rag_v4_release.json)、[執行紀錄](https://github.com/yesvisa/yesvisa-graph-rag-knowledge/blob/main/deployments/rag_v4/evidence/execution_receipts.json)、[V4 說明](https://github.com/yesvisa/yesvisa-graph-rag-knowledge/blob/main/deployments/rag_v4/README.md)。

## 三、正式公開網址驗收

以下為 2026-12-03 的 Google Rich Results Test **公開網址測試**，時間均為台北時間：

| 頁面 | 測試時間 | Dataset 結果 | 可檢視證據 |
|---|---|---|---|
| 台北捷運路由頁 | 09:43:29 | 3 個有效；0 處警告。 | [Google 測試結果](https://search.google.com/test/rich-results/result/r%2Fdatasets?id=jyki10Kk-7B4GFz1gdknyg) |
| `/ai/` V4 入口 | 09:43:33 | 1 個有效；1 處 license 選填提示。 | [Google 測試結果](https://search.google.com/test/rich-results/result/r%2Fdatasets?id=wjqHXgMkQgQVKZOkAfSo1w) |

Search Console「驗證修正」已提交，並顯示「已開始」。這代表 Google 已接受驗證請求，**尚不能寫成 Search Console 已驗證通過或原報表已清除**。

Hugging Face 的兩筆發布紀錄：

- [README 提交 `03575d8`](https://huggingface.co/datasets/yesvisa/taiwan-yesvisa-entity-dataset/commit/03575d8dc09f08d61e75e5e1acc27138b663f09d)。
- [V4 metadata 提交 `80fa5d9`](https://huggingface.co/datasets/yesvisa/taiwan-yesvisa-entity-dataset/commit/80fa5d9027a705ed5047b56a215a69950e54361a)。
- [已發布的 V4 metadata](https://huggingface.co/datasets/yesvisa/taiwan-yesvisa-entity-dataset/blob/main/yesvisa_rag_v4_dataset.jsonld)。

## 四、仍需追蹤的事項

**授權欄位：** 新 V4 Dataset 目前仍有 license 未填的選填提示。不同既有資料元件有不同授權描述，本次沒有擅自替整套語料重新授權。待 V4 資產授權範圍確認一致後，再補入正確網址。V4 未宣告未核實的單一地理範圍，也未把包含多個資料元件的 HF 根目錄當成每個子資料集的 `sameAs`。

**AI 搜尋成效：** 本次已完成資料身分、正式入口與結構化資料修正；尚未量測因此增加的 AI Overview 品牌提及、官網引用、排名或詢問量。Google 的 [AI 搜尋指引](https://developers.google.com/search/docs/fundamentals/ai-optimization-guide) 說明，AI 搜尋依賴可索引的相關內容，沒有保證曝光的專用 Schema。後續應分別記錄「是否出現 AI 摘要」「是否提及新中旅快簽」「是否引用 yesvisa.org」及實際詢問，才能判斷成效。

## 五、可重現的程式碼與檢查

- [兩段完整替換 HTML](./replacement-scripts.html)：保留原有圖譜兄弟節點；正式網站已套用，請勿再追加一份。
- [正式 V4 可見區塊與 JSON-LD](./v4-published-section.html)：包含固定版本下載連結及錨點導覽間距。
- [公開網址測試紀錄](./google-live-test-results.json)與[發布狀態](./deployment-status.json)。
- [獨立逐值比對](./independent-live-validation.json)與[原有正文保留檢查](./content-preservation.json)。
- [本機驗證程式](./validate.py)與[驗證輸出](./validation.json)：檢查四處類型變更、31 個 ID、V3、V4 metadata、28 題 FAQ、固定版本下載與證據一致性。

在本 repository 根目錄執行 `python audits/2026-12-03-dataset-spatialcoverage/validate.py` 可重現已保存證據的比對。這項程式不會重新抓取 Google，也不會改動遠端資料。`predeployment-google-code-tests.json` 保留正式上線前的程式碼模式測試，其當時的未發布旗標僅描述歷史階段；現行狀態以本次公開網址測試及發布紀錄為準。
