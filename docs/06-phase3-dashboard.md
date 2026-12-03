# Phase 3 設計文件：FastAPI 施政追蹤儀表板（原生執行）

本文件說明 Phase 3 網頁儀表板與 REST API 的設計，直接運行於 Raspberry Pi 的 Python 虛擬環境（`.venv`），不依賴 Docker，維持極低記憶體佔用與零編譯成本。

---

## 一、技術選型

* **後端框架**：`FastAPI` + `uvicorn`（自動產生 OpenAPI / Swagger 互動文件 `/docs`）
* **頁面渲染**：`Jinja2` 伺服器端渲染 + 內嵌式輕量現代 CSS（無需 Node/Webpack 編譯、內網離線也能秒開）
* **資料層**：直接共用既有的 `MonitorDB`（SQLite）、`anomaly.py` 與 `watchlist.yaml`

---

## 二、頁面與 API 端點

### 網頁介面（HTML）
| 路徑 | 說明 |
| :--- | :--- |
| `GET /` | 總覽儀表板：KPI 統計卡片、紅／綠異常與里程碑告警、可篩選之施政狀態總表、近期最新動態 |
| `GET /policies/{policy_id}` | 單一施政詳細頁：合併該施政所有「採購標案 + 縣府新聞／公告」的整合時間軸 |
| `GET /search?q=...` | 全文關鍵字搜尋所有已收錄標案與縣府新聞 |

### REST API（JSON）
| 路徑 | 說明 |
| :--- | :--- |
| `GET /api/stats` | 資料庫總覽統計 |
| `GET /api/policies` | 所有追蹤施政清單與計數（支援 `category`、`stage` 查詢參數） |
| `GET /api/policies/{policy_id}` | 單一施政詳情與整合時間軸 |
| `GET /api/alerts` | 異常告警（連續流標、停滯）與里程碑列表 |
| `GET /api/tenders` | 標案列表（支援 `q`、`policy_id`、`failed_only`、`limit`） |
| `GET /api/news` | 縣府新聞／公告列表（支援 `q`、`policy_id`、`limit`） |
| `POST /api/sync` | 手動觸發即時同步（標案 API + 縣府新聞 OpenData） |
| `GET /docs` | FastAPI 自動產生之 Swagger API 互動文件 |

---

## 三、啟動方式（Raspberry Pi 原生）

```bash
cd /media/nelson/work-disk/yunxu_monitor_hsinchugov

# 啟動儀表板（預設綁定 0.0.0.0:8000，區域網路內電腦/手機皆可連線）
.venv/bin/yunxu-monitor serve --host 0.0.0.0 --port 8000
```

若需要開機自動常駐執行，可使用 `systemd` 使用者服務或 `nohup` 背景啟動，搭配既有的每日 2am `cron` 排程即可自動更新資料。
