# 全站服務知識與 RAG 資料集 V4：公開 metadata

[官網說明與固定版本下載](https://yesvisa.org/ai/#rag-v4-dataset) · [Dataset JSON-LD](./dataset.jsonld) · [Hugging Face 鏡像](https://huggingface.co/datasets/yesvisa/taiwan-yesvisa-entity-dataset/blob/main/yesvisa_rag_v4_dataset.jsonld) · [上線驗證紀錄](../../../audits/2026-12-03-dataset-spatialcoverage/README.md)

這份 JSON-LD 已於 2026-12-03 隨官網可見說明發布，描述 2026-12-01 已建置的 V4。資料集 ID：`https://yesvisa.org/ai/#rag-v4-dataset`；Organization ID：`https://yesvisa.org/#organization`。

| 項目 | 固定發行版本 |
|---|---|
| 官網擷取來源 | 287 筆 |
| 保留文件 | 259 份 |
| 正文切塊 | 4,096 段 |
| 向量 | BGE-M3、1,024 維 |
| 索引 | FAISS IndexFlatIP |
| 發行 revision | `da29f1bd4da8e7caea5b1598a3ce5116496dcbed` |

四筆 `DataDownload` 均固定到上述發行 revision；來源 manifest 固定到 `a105651b493c462a45e092541af526b6d0ec1916`。本次沒有重建索引，也沒有將歷史捷運 V2／V3 改名為全站 V4。價格、時效、營業時間與受理條件仍以對應官網最新正文為準。

`../knowledge/observed-schema.jsonld` 是原建置時的觀察快照，不能用它推定全站目前所有 Dataset。它包含 169 個頂層節點、沒有 Dataset 定義；本次修正所涉兩筆歷史 Dataset 來自捷運頁的實際公開 JSON-LD 與 Search Console 範例。

`license` 已補為 `CreativeWork`，指向[官網 2026-12-03 版分來源授權條款](https://yesvisa.org/ai/#rag-v4-license-20261203)；本庫保存[相同版本完整條款](./LICENSE-20261203.md)。四個固定下載按其來源與原發布版本的元件條款使用，既有權利維持。[本次更新與 Google 驗證](../../../audits/2026-12-03-v4-license/README.md)另有紀錄；首次上線時的選填提示屬較早階段的歷史結果。搜尋收錄與 AI 摘要引用仍須另行觀察。

新增授權後的 Google **程式碼測試**為 1 筆有效 Dataset、0 個問題；正式網址於 2026-12-03 10:43:36（Asia/Taipei）仍回傳主機舊快取並有 1 個選填提示，尚待快取更新後取得新 URL 測試結果。兩者不能混同。
