# Phase 1 技術評估與選型

本文件記錄 Phase 1（最小可行版 MVP）的技術選型評估、架構考量與預計目錄結構。

---

## 一、選型原則

考量本專案部署於 **Raspberry Pi 4（ARM64 / 8 GB RAM / 外接 1 TB 硬碟）** 且需 24 小時穩定運作，技術選型遵循以下原則：

1. **極低依賴、ARM64 友善**：避免需要本機編譯大型 C/C++ 擴充的套件，確保安裝快速且穩定。
2. **低記憶體與省電**：Phase 1 不需常駐重型資料庫或框架，透過定時排程執行即可。
3. **易於擴充至 Phase 2 / Phase 3**：同一套資料模型與設定檔，後續可直接銜接網頁爬蟲、PDF 解析、LLM API 與 FastAPI 儀表板。
4. **資料與程式碼分離**：追蹤的施政項目與關鍵字以 YAML 管理，SQLite 資料庫與快照集中存放於外接硬碟的 `data/` 目錄。

---

## 二、技術棧評估表

| 層級 | 選用方案 | 替代方案比較 | 選用原因 |
| :--- | :--- | :--- | :--- |
| **開發語言** | **Python 3.13** + `venv` | Node.js / TypeScript、Go | 本機已內建 Python 3.13；Phase 2 需整合爬蟲、PDF 抽取與 LLM SDK，Python 生態最完整。 |
| **HTTP 客戶端** | **`httpx`** | `requests`、`urllib` | 支援現代連線池、明確 timeout 設定，未來若需平行抓取多機關 API 可直接切換至 `AsyncClient`。 |
| **設定檔管理** | **`PyYAML`** | JSON、TOML | `config/watchlist.yaml` 支援註解與多行清單，適合人工維護施政關鍵字與分類。 |
| **資料庫** | **內建 `sqlite3`** | PostgreSQL、MySQL | 免常駐 DB 服務、零維運成本、單檔好備份；對數萬筆標案與事件查詢效能綽綽有餘，未來可無痛遷移至 PostgreSQL。 |
| **原始快照** | 本地 JSON 檔案（`data/snapshots/`） | 物件儲存（MinIO/S3） | 1 TB 外接硬碟空間充裕，直接歸檔原始 API 回應即可滿足稽核與重跑需求。 |
| **報告與通知** | **Markdown 報告** + 選配 **Telegram Bot** | Email、LINE Notify（已停服） | Markdown 報告可直接留存於 `reports/` 檢視；Telegram Bot 僅需 `httpx` 發送 HTTP POST，無需額外 SDK。 |
| **定時排程** | **Linux `cron`**（或 `systemd timer`） | Celery、Airflow | 系統原生、零額外記憶體佔用，最適合每日一次的批次同步任務。 |
| **測試框架** | **`pytest`** | `unittest` | 語法簡潔、易於撰寫 fixture 測試標案解析、去重與關鍵字歸類邏輯。 |

---

## 三、Phase 1 專案目錄結構

```text
yunxu_monitor_hsinchugov/
├── config/
│   └── watchlist.yaml          # 施政追蹤主檔與關鍵字設定
├── src/yunxu_monitor/
│   ├── __init__.py
│   ├── config.py               # 讀取 watchlist.yaml 與環境設定
│   ├── db.py                   # SQLite Schema 初始化與資料存取
│   ├── pcc_collector.py        # 呼叫 pcc-api.openfun.app 擷取標案
│   ├── matcher.py              # 關鍵字比對與施政歸類
│   ├── reporter.py             # 產出 Markdown 摘要報告與選配 Telegram 通知
│   └── cli.py                  # 命令列入口（sync / report / status）
├── data/                       # SQLite 資料庫與原始 JSON 快照（.gitignore）
├── reports/                    # 自動產出之 Markdown 追蹤報告
├── tests/                      # 單元測試
├── docs/                       # 研究與設計文件
├── pyproject.toml              # 專案與相依套件定義
└── README.md
```

---

## 四、後續階段銜接規劃

* **Phase 2**：在 `src/yunxu_monitor/` 新增 `gov_news_collector.py`（縣府官網爬蟲）與 `llm_analyzer.py`（呼叫雲端 LLM API 萃取進度百分比、階段與異常）。
* **Phase 3**：新增 `web/`（FastAPI + 輕量前端）直接讀取同一份 SQLite 資料庫，並以 `docker-compose.yml` 容器化部署。
