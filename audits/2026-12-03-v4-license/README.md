# RAG V4 license 補齊與同步紀錄 · 2026-12-03

本次處理 V4 Dataset 初次上線時的選填 `license` 提示。資料集沿用 `https://yesvisa.org/ai/#rag-v4-dataset`；本次只補公開授權說明與 metadata，未重建 V4 檢索索引。

## 正式內容與修改範圍

| 位置 | 本次修改 |
|---|---|
| [官網 `/ai/`](https://yesvisa.org/ai/#rag-v4-license-20261203) | V4 JSON-LD 新增 `license`；同頁新增可見、具版本日期的授權說明與完整條款連結。 |
| [GitHub metadata](../../datasets/v4/metadata/dataset.jsonld) | 同步完全相同的 `license` 物件；補齊 metadata README 與根目錄 README 的狀態說明。 |
| [完整條款](../../datasets/v4/metadata/LICENSE-20261203.md) | 整理原有分來源條款與四個固定下載檔的適用方式，不把不同來源重新標為全包單一授權。 |
| [Hugging Face metadata](https://huggingface.co/datasets/yesvisa/taiwan-yesvisa-entity-dataset/blob/main/yesvisa_rag_v4_dataset.jsonld) | 同步 V4 JSON-LD；Dataset card 原有的缺少 license 段落改為已補齊的授權入口。 |

新增值如下：

```json
"license": {
  "@type": "CreativeWork",
  "name": "新中旅快簽 RAG V4 分來源授權條款（2026-12-03 版）",
  "url": "https://yesvisa.org/ai/#rag-v4-license-20261203"
}
```

Google 的 [Dataset 文件](https://developers.google.com/search/docs/appearance/structured-data/dataset#license) 允許 `license` 使用 URL，或帶 `name`、`url` 的 `CreativeWork`，並要求對應特定授權版本。因此本次建立日期固定的條款入口，避免指向沒有明確授權內容的檔案。

## 授權處理依據

現有資料來源包含不同條款：主知識庫及部分公開服務問答為 CC BY-NC-SA 4.0；捷運獨立資料元件為 CC BY 4.0；歷史 FAQ 等另有元件條款。Hugging Face 的整庫標籤也是 CC BY 4.0，但不能用它覆蓋每個來源另行明示的條款。

本次集中說明各元件的既有條款，保留已有效授予的 CC BY 權利；沒有對第三方或原未明示開放授權的內容新增授權。完整來源、版本與四個下載檔的對應見版本化條款。這項整理不表示已逐筆完成來源權利稽核。

## 保留內容與本機驗證

- Dataset ID、Organization ID、V4 `version`、所有原有 metadata 欄位與值均保留；metadata 唯一新增欄位是 `license`。
- 四筆 `DataDownload` 仍固定到 `da29f1bd4da8e7caea5b1598a3ce5116496dcbed`，來源 manifest 仍固定到 `a105651b493c462a45e092541af526b6d0ec1916`。
- 287 筆來源、259 份文件、4,096 段正文與 BGE-M3 1,024 維的既有資料規模不變；索引沒有重建。
- 官網 28 題 FAQ、其餘 JSON-LD 與原有頁面內容逐字保留。反向移除本次兩項新增後，應與修改前內容一致。
- `datasets/v4/knowledge/observed-schema.jsonld` 的歷史觀察快照不變。首次 spatialCoverage 稽核改用當時 metadata 的凍結副本，維持舊驗證可重現，而不把舊結果套在現在的 metadata 上。

可重現檢查見 [validate.py](./validate.py) 與 [validation.json](./validation.json)。[metadata-before.jsonld](./metadata-before.jsonld)、[metadata-after.jsonld](./metadata-after.jsonld) 及 [可見授權區塊](./license-section.html) 提供差異依據。頁面原文的比對以已取得的前後擷取檔執行；公開結果只保留雜湊與檢查結論。

## Google 驗證：新版程式碼通過，正式網址仍有舊快取

驗證結果見 [google-test-results.json](./google-test-results.json)。此紀錄區分正式網址檢索、原始內容更新與 Search Console 非同步修正驗證。

**新版 V4 程式碼測試：1 筆有效 Dataset、0 個重大問題、0 個非重大問題。** Google 已展開辨識 `license` 的 `CreativeWork`、名稱與版本網址。[檢視 Google 程式碼測試](https://search.google.com/test/rich-results/result/r%2Fdatasets?id=eI6QPWCTngBvyoGJ2nq34A)。測試輸入來自更新後官網頁面內的 V4 JSON-LD，欄位與本庫 `metadata-after.jsonld` 相同；這項結果只證明送入的 Schema 格式，不能當成正式網址已完成新版本檢索的證據。

10:32:26（Asia/Taipei）的首次補授權後測試仍看到 1 筆有效 Dataset、1 個缺少 `license` 的選填提示。檢查 Google 實際取得的 HTML，V4 `license` 與可見授權區塊均尚未出現；HTTP 回應為 `200 OK`，含 `Server: nginx`、`Age: 2932`、`X-Cache: HIT`。這證明該次測試讀到舊回應，不能據此判定新欄位格式無效。

WPVibe 的指定 URL 清快取操作回報沒有支援的快取引擎，沒有清除任何快取。WP-Optimize 後台顯示頁面快取未啟用，因此沒有更改設定或啟用新的快取。正式網址後續測試結果另外記錄，不以帶查詢參數的網址代替 canonical URL 驗證。

**截至 10:43:36 的正式網址測試仍有 1 個非重大問題。** 主機回應 `Age: 3602`、`X-Cache: HIT`，尚未證實 Google 已讀到新增授權的 canonical HTML。[該次正式網址測試](https://search.google.com/test/rich-results/result?id=pHSEKz_wHoe8331vKrV9fA)。現有 WordPress 控制介面沒有可用的主機層清快取控制；須待該層快取更新後再取得正式網址新結果。此紀錄不宣稱正式網址已達 0 個提示。

## 發布紀錄

- 完整版本條款先發布於 GitHub commit `415a895f7b058c7b873011237ae52ec55add4194`。
- 官網內容於 2026-12-03 10:31:25（Asia/Taipei）更新；可見區塊及 Schema 各精準替換一次，回讀與預期內容完全一致。
- Hugging Face metadata commit：`ab093f140fe1b1b593d91c4ca7009dc6794716a1`。
- Hugging Face Dataset card commit：`0c6b2ea7c5d07350865e6267895c3236e7fc8554`。
- 本資料夾所在提交同步 GitHub metadata、說明及驗證紀錄。既有 Hugging Face YAML 授權標籤保留，分來源條款另有說明。

本次不新增 Search Console 修正申請；較早的 spatialCoverage 修正驗證已於 2026-12-03 開始，仍須等 Google 的後續結果。結構化資料有效也不代表已收錄、一定顯示搜尋特殊版面，或獲 AI Overviews 引用。
