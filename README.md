# yunxu_monitor_hsinchugov

台灣新竹縣政府施政進度持續觀察與追蹤系統（運行於 Raspberry Pi 4 環境）。

## 快速開始（Phase 1）

```bash
# 建立虛擬環境並安裝套件
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# 同步新竹縣政府最新標案（預設抓第 1 頁，共 1,000 筆）
.venv/bin/yunxu-monitor sync --pages 1

# 查看資料庫統計
.venv/bin/yunxu-monitor status

# 產出近 90 天施政進度 Markdown 報告（輸出至 reports/YYYY-MM-DD.md）
.venv/bin/yunxu-monitor report --days 90

# 啟動 FastAPI 網頁儀表板（http://<樹莓派IP>:8000）
.venv/bin/yunxu-monitor serve --host 0.0.0.0 --port 8000

# 執行單元測試
.venv/bin/pytest -v
```

### 選配：Telegram 通知與每日排程
設定環境變數 `TELEGRAM_BOT_TOKEN` 與 `TELEGRAM_CHAT_ID` 後，加上 `--notify-telegram` 即可推播摘要。
可於 `crontab -e` 加入每日自動同步與產報告（範例為每天早上 08:30）：

```cron
30 8 * * * cd /media/nelson/work-disk/yunxu_monitor_hsinchugov && .venv/bin/yunxu-monitor sync --pages 1 && .venv/bin/yunxu-monitor report --days 30
```

## 專案文件 (`docs/`)

* [01 - 新竹縣政府重大施政盤點](./docs/01-hsinchu-policies-overview.md)：五支箭、十大交通建設、高中五大方案、智慧治理與追蹤關鍵字。
* [02 - 查詢管道與開放資料來源](./docs/02-data-sources-and-apis.md)：政府採購標案 API (`pcc-api.openfun.app`)、縣府官網、縣議會、開放資料平臺與中央審議系統。
* [03 - 施政追蹤系統架構設計](./docs/03-system-architecture.md)：Raspberry Pi 4 運行架構、資料模型、異常偵測規則與 Phase 1–3 實作路線圖。
* [04 - Phase 1 技術評估與選型](./docs/04-phase1-tech-stack.md)：Phase 1 技術棧評估、選型原則與專案目錄結構。
* [05 - Phase 2 設計文件](./docs/05-phase2-design.md)：新竹縣政府官網 OpenData JSON 整合、雙軌分析引擎（規則 + 選配 LLM）與異常告警。
* [06 - Phase 3 FastAPI 儀表板設計](./docs/06-phase3-dashboard.md)：原生 FastAPI 網頁看板、單一施政時間軸與 REST API 說明。
