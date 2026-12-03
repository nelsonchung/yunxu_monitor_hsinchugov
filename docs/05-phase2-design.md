# Phase 2 設計文件：多源整合、AI 分析與異常告警

Phase 2 在 Phase 1（採購標案追蹤）的基礎上，補齊**縣府官方新聞／公告資料源**、**規則與 LLM 雙軌智慧分析**，以及**自動化異常偵測引擎**。

---

## 一、新增資料源：新竹縣政府官網 OpenData JSON

實測新竹縣政府全球資訊網（`hsinchu.gov.tw`）提供官方 OpenData JSON 端點，可直接取得完整新聞與公告內文，不需依賴脆弱的 HTML 爬蟲：

| 來源名稱 | 端點 | 內容欄位 |
| :--- | :--- | :--- |
| **新竹縣政府－縣府新聞** | `https://www.hsinchu.gov.tw/OpenData.aspx?SN=704FC0B2EE7500E4` | `title`, `Description`（全文 HTML）, `Date`, `Writer`, `Contact`, `Source`, `CategoryName` |
| **新竹縣政府－一般公告** | `https://www.hsinchu.gov.tw/OpenData.aspx?SN=34EEE15E9B7590A3` | 同上（涵蓋都市計畫公開展覽、工程公告、招標與補助公告） |

每次同步同樣會將原始 JSON 備份至 `data/snapshots/`，並透過 `Source` URL 去重寫入 SQLite `gov_news` 表。

---

## 二、雙軌分析引擎 (`analyzer.py`)

為了兼顧**零成本立即可用**與**進階語意理解**，Phase 2 採雙軌設計：

1. **規則萃取層（Rule-based，預設啟用、零外部成本）**：
   * 清理新聞 HTML 並抽取內文關鍵句。
   * 以正規表示式自動偵測**工程進度百分比**（例如：`進度達 73.22%`、`進度超前 80%`）與**預計完工期程**（例如：`預計 2027 年上半年完工`、`預計 116 年完工`）。
   * 偵測**重大里程碑關鍵字**（`完工`、`啟用`、`動工`、`開工`、`決標`、`都委會通過`、`備查`、`首屆招生`）並推斷階段。
2. **雲端 LLM 強化層（可選配，直接使用 `httpx`，免裝重型 SDK）**：
   * 若設定環境變數 `GEMINI_API_KEY`（預設使用 `gemini-2.0-flash`）或 `OPENAI_API_KEY`（支援任何 OpenAI-compatible 端點），執行 `yunxu-monitor analyze --use-llm` 即可呼叫 LLM 對命中施政的新聞與標案產出：
     * 更精準的一句話白話摘要（`summary`）
     * 結構化階段判斷（`stage`）
     * 抽取進度百分比（`progress_pct`）與預計期程（`target_date`）
   * 若未設定 API Key 或呼叫失敗，系統會自動無縫降級回規則萃取層，不中斷每日排程。

---

## 三、異常偵測引擎 (`anomaly.py`)

整合標案與縣府新聞後，系統自動掃描並產出三類告警：

1. **連續流標告警（`repeated_failed_bid`）**：同一施政項目在統計區間內出現 `無法決標` ≥ 2 次（可於 `watchlist.yaml` 調整門檻）。
2. **進度停滯告警（`stale_policy`）**：列管施政項目超過 90 天沒有任何標案或縣府新聞更新（區分「從無紀錄」與「久未更新」）。
3. **重大里程碑事件（`milestone`）**：縣府新聞或標案命中「動工／決標／完工／都委會審議通過」等重大進展時，於報告頂部優先標示。

---

## 四、資料庫擴充 (`db.py`)

在既有 `policies`、`tenders`、`raw_snapshots` 之外新增：
* `gov_news`：儲存縣府新聞與一般公告（含去重鍵 `source_url`、純文字內文、命中施政、抽取之進度 %、摘要與里程碑標記）。
* `policies` 新增 `progress_pct`、`target_date`、`latest_summary` 欄位，整合「標案 + 新聞」兩大來源自動更新最新狀態。
