# Matchday Lab Research 7.5 — 獨立研究原型

與原本報告網站完全分離。本專案不使用舊 Render 網址，不需要 API Key，不改動原專案。現階段未部署、未以實際 CSV 完成訓練；無模型時網站顯示尚未訓練，而不顯示假預測。

## Windows 本機啟動

安裝 Python 3.11 或 3.12，解壓縮後雙擊 `run.bat`（會安裝套件、下載資料、訓練並啟動）。也可於 PowerShell 在本資料夾逐步執行：

```powershell
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe research.py all --years 8 --league EPL
.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8001
```

開啟 http://127.0.0.1:8001。先測英超，其餘聯賽使用 `research.py all --years 8`。資料下載失敗時保留已有 CSV；亦可手動從 https://www.football-data.co.uk/data.php 下載放入 `data/EPL/` 等聯賽資料夾。歐冠需自行取得有權使用的真實 CSV，放 `data/UCL/`，至少包含 Date,HomeTeam,AwayTeam,FTHG,FTAG，且比分為常規時間，名稱需統一；不會假裝已有歐冠資料。

## 功能

- 最近十場、主客場攻防、Elo、所選賽事內休息天數及 14 天密集度
- Poisson、Dixon-Coles 低比分校正、XGBoost / LightGBM Poisson 進球迴歸、等權機率融合
- 按日期分割訓練／驗證／測試，依驗證比分 log loss 選模；同日賽果不進入同日特徵。另以全部可用資料重訓部署模型。
- 顯示五個模型的結果及測試集準確率、精確比分、前五比分、比分與勝和負 log loss
- 近期 Elo 折線、比分熱力圖、近期賽果、人工缺席情境（另以 Poisson 模擬，未校準）
- SQLite 保存未來日期基準預測；同對戰日期模型不可覆寫；重新下載及訓練後比對已完賽 CSV。改期與名稱差異需要人工核對。

## 限制

資料來源與球隊名稱覆蓋不保證完整。五大聯賽 CSV 不含所有賽事、正式先發、球員名單、傷兵；本原型暫時不提供原版 ESPN 即時名單功能。疲勞與休息僅基於所選賽事，且最新資料後的日期無法預見尚未匯入的其他比賽。日期由使用者輸入、不是正式賽程，不能自動證明開賽時間；紀錄僅接受未來日。現有模型是研究原型，不能保證比舊版準確。CSV 運用應遵守供應商授權。測試資料僅用於程式測試，不會隨附模型或回測成績。

## 更新與部署

`research.py all` 重新下載與訓練；`research.py train` 只訓練本地 CSV。資料庫為本機 SQLite。若獨立部署到 Render，使用另一個 Web Service、`pip install -r requirements.txt` 與 `uvicorn app:app --host 0.0.0.0 --port $PORT`，先另行提供訓練產物及持久化資料目錄；免費服務重啟可能丟失 SQLite，不建議在未完成持久化及存取權限前公開保存功能。本專案目前優先本機運行。不要把任意來源的 joblib 模型載入，僅使用自己訓練的產物。
