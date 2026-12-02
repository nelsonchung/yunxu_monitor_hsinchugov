# 施政進度持續觀察系統架構設計

本文件說明如何在本機 Raspberry Pi 環境中，建置一套 24 小時常駐運作的「新竹縣政府施政進度持續觀察系統」。

---

## 一、目標運行環境（Raspberry Pi 4）

* **硬體**：Raspberry Pi 4 Model B（4-core ARM64 Cortex-A72 @ 1.8 GHz, 8 GB RAM）
* **儲存空間**：外接 1 TB 硬碟掛載於 `/media/nelson/work-disk`（資料庫、快照與日誌皆存放於此，避免頻繁讀寫損耗系統 SD 卡）
* **作業系統與預裝工具**：Debian 13 (trixie) 64-bit、Python 3.13、Node.js v24、Docker、Git

---

## 二、系統整體架構

本系統以**「施政項目（Policy）」為核心**，持續彙整來自採購標案、縣府新聞、議會與中央審議的異質資料，轉化為可追蹤的時間軸與異常告警。

```mermaid
flowchart LR
    subgraph Sources["資料來源層"]
        PCC["政府採購標案 API\n(pcc-api.openfun.app)"]
        GOV["縣府/局處官網\n(新聞稿 / RSS / 專區)"]
        COUNCIL["新竹縣議會 / 中央都委會\n(會議紀錄 / PDF)"]
    end

    subgraph Collectors["排程擷取層 (Python)"]
        SCHED["Cron / APScheduler"]
        FETCH["API 擷取 / 爬蟲 / PDF 抽取"]
    end

    subgraph Pipeline["處理與 AI 歸類層"]
        DEDUP["去重與變更偵測"]
        LLM["關鍵字初篩 + 雲端 LLM 結構化萃取\n(歸類施政 / 判斷階段 / 抽取進度%)"]
    end

    subgraph Storage["儲存層 (/media/nelson/work-disk)"]
        DB["SQLite / PostgreSQL"]
        SNAP["原始資料快照 (JSON/HTML/PDF)"]
    end

    subgraph Output["呈現與通知層"]
        WEB["Web 儀表板\n(進度條 / 時間軸 / 異常列表)"]
        BOT["Telegram / LINE Bot\n(即時告警 + 每週摘要)"]
    end

    PCC --> FETCH
    GOV --> FETCH
    COUNCIL --> FETCH
    SCHED --> FETCH
    FETCH --> DEDUP
    DEDUP --> SNAP
    DEDUP --> LLM
    LLM --> DB
    DB --> WEB
    DB --> BOT
```

---

## 三、核心資料模型設計

初期建議使用 **SQLite**（單檔易備份、極低記憶體開銷），未來若需多人存取可無縫遷移至 Docker **PostgreSQL**。

### 1. `policies`（施政主檔）
| 欄位 | 型別 | 說明 |
| :--- | :--- | :--- |
| `id` | TEXT (PK) | 施政唯一代碼（如 `traffic-tai1-alt`） |
| `name` | TEXT | 施政名稱（如「台1線替代道路新闢工程」） |
| `category` | TEXT | 分類（五支箭 / 十大交通 / 高中五大方案 / 智慧治理） |
| `department` | TEXT | 主責局處（如工務處、產業發展處） |
| `keywords` | JSON | 追蹤與初篩關鍵字陣列 |
| `stage` | TEXT | 目前階段（`規劃中` / `審議中` / `招標中` / `流標卡關` / `施工中` / `已完工`） |
| `progress_pct` | REAL | 最新已知進度百分比（可為 NULL） |
| `target_date` | TEXT | 最新公開預計完工/達成日期 |
| `last_event_at` | DATETIME | 最後一次有進度更新的時間 |

### 2. `events`（時間軸事件）
| 欄位 | 型別 | 說明 |
| :--- | :--- | :--- |
| `id` | INTEGER (PK) | 事件編號 |
| `policy_id` | TEXT (FK) | 關聯的 `policies.id` |
| `event_date` | DATE | 事件發生或公告日期 |
| `source_type` | TEXT | `pcc_tender` / `gov_news` / `council_pdf` / `central_review` |
| `title` | TEXT | 原始標題 |
| `summary` | TEXT | AI 整理之一句話重點摘要 |
| `extracted_stage` | TEXT | 本事件推斷之階段 |
| `extracted_progress` | REAL | 本事件提及之進度 %（若有） |
| `source_url` | TEXT | 原文連結 |
| `raw_snapshot_id` | INTEGER (FK) | 對應原始備份檔 |

### 3. `tenders`（關聯標案）
| 欄位 | 型別 | 說明 |
| :--- | :--- | :--- |
| `unit_id` | TEXT | 機關代碼（如 `3.76.44`） |
| `job_number` | TEXT | 標案案號 |
| `policy_id` | TEXT (FK) | 關聯施政項目（可為 NULL） |
| `tender_name` | TEXT | 標案名稱 |
| `tender_type` | TEXT | 招標 / 決標 / 無法決標（流標） / 變更 |
| `budget_amount` | INTEGER | 預算金額 |
| `award_amount` | INTEGER | 決標金額 |
| `announced_at` | DATE | 公告日期 |

### 4. `raw_snapshots`（歷史快照）
保存每次抓取的原始 JSON、HTML 或 PDF 雜湊值與檔案路徑，確保即使官方網頁改版或移除舊公告，仍保有可查證的歷史紀錄。

---

## 四、異常偵測與告警規則

系統可於每日分析後自動標記以下異常訊號，主動推播通知：
1. **連續流標告警**：同一施政相關標案出現「無法決標／流標」≥ 2 次。
2. **進度停滯告警**：列管重大施政超過 90 天沒有任何標案或官方進度更新。
3. **期程延後告警**：新公告提及的預計完工日較前一次紀錄延後。
4. **重大里程碑推播**：關鍵字命中「決標」、「動工」、「都委會通過」、「完工啟用」時即時通知。

---

## 五、分階段實作路線圖（Roadmap）

### Phase 1：最小可行版（MVP）
* 建立專案目錄結構與 `watchlist.yaml`（定義欲追蹤之施政清單與關鍵字）。
* 實作 `pcc-api.openfun.app` 標案擷取器（`unit_id=3.76.44`）與 SQLite 儲存。
* 實作基礎關鍵字比對，產出每日／每週 Markdown 進度報告或發送 Telegram 通知。
* 設定 Linux `cron` 或 `systemd timer` 於樹莓派定時執行。

### Phase 2：多源整合與 AI 智慧分析
* 加入新竹縣政府官網新聞與重點局處公告爬蟲。
* 串接雲端 LLM API，自動執行「事件歸類、階段判讀、進度百分比抽取、白話摘要」。
* 加入異常偵測（流標、停滯、延期）與自動告警推播。
* 擴充縣議會定期會施政報告與內政部都委會 PDF 文本抽取。

### Phase 3：視覺化儀表板與容器化部署
* 使用 FastAPI + 輕量前端（或 Streamlit）建立施政進度看板（時間軸、進度條、標案統計）。
* 使用 `docker-compose`（ARM64 相容映像檔）封裝整個服務，方便備份與長期維護。
