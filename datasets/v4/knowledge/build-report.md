# YesVisa V4 官網正文與知識圖譜重建紀錄

盤點日期：2026 年 12 月 1 日（Asia/Taipei）。這份紀錄描述本次實際抓取與離線建置；沒有修改官網的頁面、Schema 或 Bing 商家資料。

## 正文抓取已完成

WordPress 已發布內容共 287 筆：209 個 Pages、78 篇 Posts。Sitemap 的 193 個頁面與 70 篇文章全部包含於這個聯集。287 筆都取得完整公開 HTML 與 main 正文，最終 HTTP 狀態全部為 200，沒有未完成正文；分類與作者彙整頁不納入客服正文。

- 265 個不同 canonical URL。
- 267 個不同正文雜湊。
- 19 個請求最終轉向其他網址；這個數字不宣稱各次轉址均為 301。
- 2 個頁面帶 noindex。
- 清理後正文合計 928,398 字元；這不是 Embedding 或索引數量。
- HTML、文字、JSON-LD、canonical、robots、最後修改時間、抓取時間、來源與雜湊均保留，見 [固定版本來源清單](https://huggingface.co/datasets/yesvisa/taiwan-yesvisa-entity-dataset/resolve/a105651b493c462a45e092541af526b6d0ec1916/yesvisa_rag_v4_source_manifest.json) ；逐頁原始檔案路徑是建置時的稽核位置，完整檢索資產另存於相同 Hugging Face 資料集。

## Service 與實體重建

| 項目 | 實際結果 |
| --- | --- |
| 觀察到的 Service ID | 141 個 |
| 在其擁有的 canonical 頁面有定義 | 75 個 |
| 只在其他頁面觀察到定義 | 66 個，包括英文門市定義及預覽頁引用 |
| 來自 noindex 頁面、已標記不得投入正式圖譜 | 4 個 |
| 其餘可保留的 Service 觀察節點 | 137 個；營運事實仍須套用衝突與來源規則 |
| 舊版 19 個 Service ID | 19 個完整保留 |
| 正式營運門市 | 7 間，原有 ID 完整保留 |
| 新埔 | 實際 ID 為 /chain-store/xinpu/#branch，Node_08，預計 2026-12-18 開幕，禁止當前到店導流 |
| 搜尋意圖 | 19 個 SearchIntent 記錄；此為自訂資料欄位，不宣稱是 schema.org 類別 |
| observed-schema.jsonld | 169 個不同頂層 ID；保留觀察原文供稽核，不能直接當作全站已部署 Schema |

四個核心需求的實際關係如下：

| 搜尋意圖 | canonical 頁面 | 實際 Service 片段 ID |
| --- | --- | --- |
| 台胞證申請 | /taiwan-compatriot-permit/ | #service |
| 台胞證自己辦 | /taiwan-compatriot-permit/self-application/ | #passport-verification |
| 台胞證哪裡辦 | /taiwan-compatriot-permit/where-to-apply/ | #service |
| 台胞證推薦 | /taiwan-compatriot-permit/recommendation/ | 沒有觀察到 Service；連到既有 #webpage |

沒有為關鍵字強行建立不存在的 Service。舊資料中的 /no-passport/#service、/12-hour/#service 等保留在相容候選清單，未直接宣告 sameAs。

## 必須保留的回答限制

官網現存「週五送 24H、週六可取」與「1 天件週末順延至下一製證工作日」兩套矛盾說法。後者的急件總頁修改時間反而較新，不能將它一律稱為舊資訊。conflicts.json 記錄 68 段精確原文及來源，標為需要真人確認；客服不應自動承諾週六或週一取件。一般已完成證件在營業日取件，與這個製證日期衝突是兩個問題。

「工作日上午 11 點前到店即可、不必 11 點前完成收件」在目前正文一致可見。台中台灣大道店的完整地址依門市正文與同頁新版 Schema 採「臺中市西區臺灣大道二段300號之3，B棟9樓之3」。同頁其他 Schema 仍有舊縮寫，因此保留重複定義稽核，沒有偷偷修改來源網站。

七間門市的 Bing YPID 已從各自官網 Schema 取得。七條 Bing 連結公開抓取均回傳 HTTP 200，但只提供前端程式框架，沒有可核對的商家名稱／地址；因此全部保持 externally_verified:false，不宣稱已完成 Bing 商家身份比對或同步。

## 交付檔案與驗證

- knowledge.json：含來源、實體、141 個 Service 觀察記錄、19 個意圖、相容候選與回答限制的完整知識 JSON。
- observed-schema.jsonld：來源實際觀察節點；自訂控制欄位留在 knowledge wrapper，避免冒充 schema.org 欄位。
- service-inventory.json：Service 全站觀察盤點。
- duplicate-audit.json：8 個同頁實體定義變體與挑選依據。
- conflicts.json：營運說法衝突、地址正規化、新埔開幕狀態。
- [固定版本來源清單](https://huggingface.co/datasets/yesvisa/taiwan-yesvisa-entity-dataset/resolve/a105651b493c462a45e092541af526b6d0ec1916/yesvisa_rag_v4_source_manifest.json)：287 筆完整來源證據。
- validation.json：12 項實際一致性檢查全部通過，含檔案 SHA-256。
- bing-check.json：七條公開 Bing 識別網址的實際檢查結果。

本紀錄的「正文完成」和「圖譜重建完成」不等於 BGE-M3 Embedding、向量索引、Hugging Face 上傳或 LINE 正式回覆已完成；那些環節應引用各自的執行證據。


## 重建工具與輸入

`tools/rag_v4/extract_public.py`、`extract_additional.py` 抓取公開正文；`audit_conflicts.py`、`audit_schema.py` 產生稽核；`build_knowledge.py` 重建知識圖譜。使用 Python 3、beautifulsoup4、lxml。設定 `YESVISA_RAG_EXTRACT_DIR` 為工作目錄的 `wp_extract` 目錄，設定 `YESVISA_REPO_DIR` 為此 Git repository 根目錄。擷取器使用該目錄上一層的 `wp_inventory.json`、`site_api/posts-1.json` 和 `sitemap/`；若缺少，會經公開 WordPress API 和 Sitemap 重新取得。

依序執行 extract_public.py、extract_additional.py、audit_conflicts.py、audit_schema.py、build_knowledge.py。原始工具的輸出名稱保留於工作目錄；本目錄的發行檔案已重新命名，來源指向上方固定版本 Hugging Face manifest。此流程不會改寫官網，也不會自動啟用新埔或解除人工確認條件。
