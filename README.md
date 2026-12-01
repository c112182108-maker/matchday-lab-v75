# ⚽ AI Football Prediction System — Matchday Lab V7.5

> 足球數據分析 × 統計機率 × 機器學習｜零月費研究平台

**[立即體驗線上系統](https://matchday-lab-v75-research.onrender.com/)** · [系統架構](ARCHITECTURE.md) · [開發與驗證紀錄](DEVELOPMENT_PROGRESS.md) · [API 文件](https://matchday-lab-v75-research.onrender.com/docs)

## 一、基本資料

| 項目 | 內容 |
| --- | --- |
| 班級 | 資管三乙 |
| 專題名稱 | AI Football Prediction System |
| 系統名稱 | Matchday Lab Research V7.5 |
| 研究方向 | 足球比分預測、資料分析與機器學習 |

## 二、專題介紹

本系統以真實足球賽果為基礎，結合 Poisson 機率分布、Elo 評分及機器學習，預測比賽的 90 分鐘精確比分與勝和負機率。V7.5 延續 V5.5 的足球分析概念，加入可重現的歷史回測、模型比較、球員缺席情境與持久化預測紀錄。

## 三、主要功能

- 支援英超、西甲、義甲、德甲、法甲及 UEFA Champions League。
- 六種預測模型、比分機率熱力圖、前五可能比分及勝和負機率。
- 近期戰績、近五次交手、近十場對手 Elo 強度、當季攻防統計。
- 球員名單與可自訂位置的缺席情境分析。
- 聯賽參考積分榜、理論及個人球隊 Tier List。
- 111 支不同球隊的本地隊徽，以及手機瀏覽介面。
- 時間順序回測、模型評估及預測紀錄與實際賽果核對。

## 四、模型與演算法

| 模型 | 運算概念 |
| --- | --- |
| Poisson | 估計主客隊進球率與比分機率 |
| Dixon-Coles | 校正低比分間的相關性 |
| Elo | 依歷史實力差及主場優勢估計結果 |
| XGBoost | 梯度提升迴歸，估計進球率 |
| LightGBM | 梯度提升迴歸，估計進球率 |
| Ensemble | 將前五種模型的比分分布等權平均 |

每種模型輸出 24×24 比分機率矩陣，總機率為 1。使用 18 項賽前特徵，按日期約 70%／15%／15% 分為訓練、驗證及測試資料，避免將未來賽果用於賽前特徵。以驗證集比分 Log Loss 選模，測試集獨立評估。

截至 2026-12-01，部署資料包含 16,092 場賽果；固定回測資料包含 15,656 場歷史賽事，其中測試集為 2,189 場。具體成績見 [開發與驗證紀錄](DEVELOPMENT_PROGRESS.md)。

## 五、系統架構與技術

| 層級 | 技術 |
| --- | --- |
| 前端 | HTML、CSS、JavaScript |
| 後端 | Python 3.12、FastAPI、Uvicorn |
| 模型 | Poisson、Dixon-Coles、Elo、XGBoost、LightGBM、Ensemble |
| 資料庫 | SQLite（本機）、Neon PostgreSQL（雲端） |
| 部署 | Docker、Render、GitHub；Vercel 舊連結重新導向 |

```mermaid
flowchart LR
    A[真實歷史賽果] --> B[資料清理與賽前特徵]
    B --> C[六模型訓練與回測]
    C --> D[FastAPI]
    D --> E[網頁分析與比分預測]
    D <--> F[SQLite / PostgreSQL]
```

## 六、版本演進

| 比較項目 | V5.5 原型 | V7.5 研究版 |
| --- | --- | --- |
| 預測 | Hybrid Poisson | 六模型機率分布 |
| 評估 | 原型估算 | 時間順序回測與獨立測試 |
| 球隊分析 | 近期戰績 | Elo、交手紀錄、攻防與 Tier List |
| 資料 | API-Football | 授權歷史資料與當季快照 |
| 部署 | 分離式前後端 | 獨立 FastAPI / Docker 服務 |

## 七、研究限制與未來方向

預測為統計估算，不保證賽果。積分榜及名單受資料更新與授權限制，不等於即時官方資料。手動傷停情境不等於已驗證的球員級機器學習模型。後續可研究陣容戰術視覺化、球員級歷史特徵及更完整的模型校準；這些方向不代表已在 V7.5 完成。

---

## 八、開發者操作與完整技術文件

以下保留既有安裝、資料授權、部署、測試及各版本功能細節，便於重現研究與維護系統。

## 啟動

使用 Python 3.12。本機預設採 SQLite，下載及訓練皆不需金鑰。Windows 可雙擊 `run.bat`，或在 PowerShell 將下列 `python` 與安裝路徑改用 `py -3.12` 及 `.venv\Scripts\python.exe`。Linux、macOS 可執行：

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python research.py all --years 8 --as-of 2026-12-01
.venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port 3000
```

瀏覽 `http://127.0.0.1:3000/`。官方 OpenAPI 介面在 `/docs`。Linux 的 LightGBM 需要 `libgomp1`，macOS 若缺少 OpenMP 可依 LightGBM 安裝文件安裝 `libomp`。`MATCHDAY_TIMEZONE` 預設為 `Asia/Taipei`，用於日期切換及賽前保存門檻。

```sh
docker build -t matchday-lab-v75 .
docker volume create matchday-v75-data
docker run --rm -p 127.0.0.1:3000:10000 \
  -e MATCHDAY_DATA_DIR=/app/data -v matchday-v75-data:/app/data matchday-lab-v75
```

Docker 會在建置時下載固定版資料、訓練與執行整合測試。受組織 HTTPS 代理影響時，以 `--secret id=proxy_ca,src=/path/to/trusted-combined-ca.pem` 傳入含系統根憑證和組織 CA 的 bundle。憑證只在 BuildKit 步驟掛載。不要停用 TLS 驗證。

## 資料更新與可用性

- `research.py download --years 8` 下載八個已完結賽季和來源中可取得的本季資料。`train` 使用本地快照，`all` 依序執行兩者。`--league EPL` 等可限定單一賽事。完整六項快照可提供較廣的賽程密集度計算。
- [五大聯賽 JSON](https://github.com/openfootball/football.json/blob/master/LICENSE.md) 和 [歐冠 football.txt](https://github.com/openfootball/champions-league/blob/master/LICENSE.md) 均為 OpenFootball CC0。每季報告包含固定 Git revision 的網址與原始檔 SHA-256。西甲和義甲 2024/25 末輪以相同授權的 [西甲原始庫](https://github.com/openfootball/espana) 與 [義甲原始庫](https://github.com/openfootball/italy) 補齊。
- 西甲及義甲預測資料截至 2026-11-30，英超、德甲及法甲截至 2026-11-29，歐冠截至 2026-11-25。快照中的未來賽程會作為選單，日期與開賽時間應向賽事主辦方核對。管理員亦可放入獲准使用的 `data/<聯賽代碼>/*.csv`（欄位 `Date,HomeTeam,AwayTeam,FTHG,FTAG`，日期為 ISO，比分為 90 分鐘，未來賽程的比分兩欄可留空）並執行 `research.py train --include-local`。同場比分若互相衝突，程式會停止，除非已有賽事官方核對紀錄。
- [OpenLigaDB 快照](snapshots/openligadb/README.md) 以 ODbL 1.0 提供英超、德甲與歐冠的當季補充賽果與賽程。建置使用版本庫中的快照。預測、近期戰績及紀錄核對使用最新快照。驗證、選模和測試保持原固定資料，因此仍可重現回測成績。
- [維基百科快照](snapshots/wikimedia/README.md) 以 CC BY-SA 4.0 提供西甲、義甲和法甲的日期及完賽比分。快照標明文章修訂版本並和既有賽果交叉比對。維基百科在此用於補充已完成的賽事。
- [Football-Data](https://www.football-data.co.uk/data.php) 當前條款限制自動化資料訓練用途。預設管線使用 CC0 來源；本地匯入只接受操作者有權使用的資料。

若要更新 OpenLigaDB，操作者可執行下列指令，檢視快照差異及來源後提交。`--league` 可限單一支援賽事。此流程由操作者低頻觸發，網站查詢直接讀取快照。API 暫時不可用時，既有快照和部署可繼續使用。`research.py train --baseline-only` 只建置 CC0 基準。 [OpenLigaDB 使用規範](https://www.openligadb.de/en/terms-of-use)

```sh
.venv/bin/python openliga.py --season 2026
.venv/bin/python research.py train --years 8
.venv/bin/python tests/smoke.py
```

維基百科刷新可執行 `.venv/bin/python -m pip install beautifulsoup4` 和 `.venv/bin/python wiki_results.py --as-of 2026-12-01`，日期改用要建立快照的日期。檢視文章修訂與最新比分，再重訓並執行測試。建置與網站執行階段直接使用快照，無須安裝解析工具。

### V7.5.4 自動球員名單

選擇兩隊後，優先使用已匯入的授權名單；若沒有名單，從 English Wikipedia 查閱目前一隊名單（CC BY-SA 4.0），附文章修訂來源及日期。僅限當日或未來賽事，不把目前陣容用於歷史回測。支援背號、位置及點選加入缺席情境，不代表已確認先發或傷停；未提供的統計保持空白。來源格式或服務無法辨識時，保留外部連結與手動輸入。伺服器以十五分鐘快取降低請求量，另有同一文章修訂版 HTML 與文章頁面備援；可設定 `MATCHDAY_WIKI_SQUADS=0` 停用。無須新增付費 API 或變更 Neon。

### ESPN、球員數據與傷停

選定兩隊後，介面會提供 [ESPN 球隊目錄](https://www.espn.com/soccer/teams/_/league/eng.1)。有 `espn_team_id` 的球隊會連到該隊 ESPN 名單。依 [Disney／ESPN 使用條款](https://disneytermsofuse.com/english/)，即時自動擷取需要適用授權。目前提供官方連結與獲授權的離線匯入，部署不需要付費名單服務。

```sh
.venv/bin/python squad_data.py /path/to/authorized-espn-roster.json \
  --espn-as-of 2026-12-01 --output data/squads.json
.venv/bin/python squad_data.py data/squads.json
```

`data/squads.json` 是球隊物件陣列。球隊必填 `club`、`as_of`、`source_url`、`provider`。`provider` 接受 `ESPN`、`club`、`league`、`other`。若有統計，提供 `stats_scope` 註明賽季與賽事。`players` 的項目包含 `name`、`position`（`attack`、`mid`、`def`、`gk`），以及可選的 `minutes`、`goals`、`assists`。滿 270 分鐘且欄位齊全時，畫面計算每 90 分鐘進球加助攻。

`availability` 的項目包含 `name`、`position`、`status`（`injured`、`suspended`、`doubtful`）、`fixture_date`、`reported_on`、`source_url`。可匯入獲授權的俱樂部或聯賽公告，並在畫面上選擇加入手動情境。基準模型使用歷史球隊資料，球員統計與手動權重只供對戰分析。公用部署可透過 `MATCHDAY_SQUADS_FILE` 指向掛載的授權快照。

### 保存與核對

基準預測可保存至 SQLite 或 PostgreSQL。選擇明日或以後，避免今日比賽開球時間不明。同聯賽、主客隊、日期和模型的紀錄保留初次結果。更新賽果及重訓後，紀錄頁依聯賽、球隊和日期核對。改期或缺漏時，管理員可透過 `POST /api/records/{record_id}/result` 輸入實際日期、90 分鐘比分及賽事方網址。此端點保留人工核對來源，原始預測不變。

## 零月費部署

| 元件 | 方案 |
| --- | --- |
| Web 與 API | 新建 [Render Free Docker Web Service](https://render.com/docs/free)，接本倉庫。選擇獨立 workspace 可讓此服務使用自己的月度免費時數。 |
| 紀錄資料庫 | 建立獨立 [Neon Free](https://neon.com/pricing) PostgreSQL 專案，使用連線字串中要求的 SSL 參數。 |

1. PR 合併後，在 Render 的獨立 workspace 選 **New → Blueprint**，連接 `matchday-lab-v75`，確認僅建立 `matchday-lab-v75-research` 且方案為 `free`。也可手動建立 Docker Web Service、使用 repo 根目錄的 `Dockerfile`，並設健康檢查 `/api/ready`。
2. 設定 `MATCHDAY_CLOUD=1`。將 Neon 連線字串放在 `MATCHDAY_DATABASE_URL` secret。產生一組高強度 `MATCHDAY_RECORD_TOKEN`，存為 secret，勿提交到 Git。需要寫入的管理員在頁面輸入權杖，或提供 `Authorization: Bearer …`。其他訪客可預測及讀取紀錄。缺少 Neon 時，紀錄端點回報 503，服務會繼續提供已訓練的預測。
3. 等待 Docker 建置及健康檢查通過。打開部署網址，確認 `/api/ready` 列出六項賽事，測試一筆未來比賽，並以帶權杖的帳號驗證保存。重啟服務後，預測紀錄應仍在 Neon。
4. 資料更新時，審閱新的 CC0 revision、調整快照日期並重跑測試，再手動部署。部署設定預設關閉自動部署觸發。

Render Free 有閒置休眠、冷啟動、每 workspace 每月 750 免費 instance-hours 及資源用量限制。Neon Free 也有運算、儲存與流量配額。在各供應商使用免費方案及免費配額，超過配額時維持免費並接受暫停或限流。

公開網站、隊徽和 API 均由 Matchday Lab 的獨立 Render 服務提供。已連接 GitHub 的 Vercel 網址透過 `vercel.json` 以 307 將舊連結導向該服務。新版本部署至 Render 後，確認 `/api/ready` 回傳 6 個賽事，再檢查球隊選擇、預測和積分榜。使用 API 的客戶端請直接使用 Render 網址。 [Matchday Lab 公開站](https://matchday-lab-v75-research.onrender.com/) · [Vercel 重新導向說明](https://vercel.com/docs/redirects)

## 測試

```sh
.venv/bin/python tests/smoke.py
.venv/bin/python -m pip install -r requirements-test.txt
.venv/bin/python -m playwright install chromium
MATCHDAY_DATA_DIR="$(mktemp -d)" .venv/bin/python -m uvicorn \
  --app-dir tests browser_server:app --port 3100
```

在另一個終端執行 `.venv/bin/python tests/browser.py`。瀏覽器測試固定在報告快照時間，使用已下載的真實賽程與獨立暫存 DB。若使用系統 Chromium，可指定 `MATCHDAY_CHROMIUM`。若要重播 PostgreSQL 流程，以 `SMOKE_POSTGRES_URL` 指向獨立且空白的測試資料庫，再執行 `python tests/smoke.py RealDataSmoke.test_prediction_scenarios_and_settlement`。模型產物為 `models/*.joblib`，只載入自己或可信建置所產生的產物。

### V7.5.6 缺席表單
手機版「新增缺席球員」本身提供主客隊與球員姓名下拉選單；選擇姓名自動填入位置，切換球隊清除舊選擇。只有明確選擇其他球員才顯示手動姓名欄。預測前必須選擇有效姓名。

### V7.5.7 雙球隊 Tier List
每個賽事按服務中模型的 Elo（小數一位）由高到低排序，依名次平均劃分 S/A/B/C/D/E 六級，同分同級；無歷史 Elo 者不分級。各賽事 Elo 獨立計算，不能直接跨聯賽比較。個人分級可以空白開始或複製理論分級再調整，按賽事保存在瀏覽器 localStorage；不需管理員權杖，不影響模型或寫入 Neon，也不跨裝置同步。

### V7.5.14 球隊隊徽

目前五大聯賽與歐冠的 111 支不同球隊均有本地隊徽。主客隊選擇、球員名單、比分結果、積分榜與兩種 Tier List 共用球隊識別。網頁從同一網站載入 PNG／JPEG。圖檔載入失敗時顯示隊名縮寫。

28 張由 Wikimedia Commons 提供，2 張由使用者提供，81 張來自 football-logos.cc。新增隊徽保留原比例，裁掉透明留白後縮至最長邊 128 像素。依來源條款，這批隊徽用於非商業研究的球隊識別，須保留來源標註。隊徽權利屬各球隊或相關權利人。 [隊徽來源 football-logos.cc](https://football-logos.cc/) · [使用與標註條款](https://football-logos.cc/license/)

`/api/crest-credits` 提供逐隊來源、使用條件、圖檔和覆蓋統計。賽季名單更新時，先以 `sync_crests.py` 更新 Commons 清單，再人工核對其他球隊的來源路徑。需要更新補充圖檔時，以已安裝 ImageMagick 的環境執行 `python sync_editorial_crests.py`，檢視資料及圖檔變更後執行 `python verify_crests.py`。建置和瀏覽時均使用已存入專案的圖檔。

### 聯賽積分排名與 ESPN
六項賽事提供 ESPN 排名連結。五大聯賽以已收錄當季賽果計算參考排名，非即時官方排名；歐冠不混算資格賽和淘汰賽。取得適用 ESPN 自動存取與圖片展示權利後才設定 `MATCHDAY_ESPN_DISPLAY_AUTHORIZED=1`；此時每五分鐘快取 ESPN 排名及圖片來源，失敗保留本地圖檔或縮寫。預設關閉，模型和資料庫不使用 ESPN 資料。取得時間不等於賽事即時更新。

### V7.5.12：V5.5 分析功能整合
保留六種模型、訓練與回測、雙 Tier List、傷停情境、積分榜和紀錄資料庫。新增所選賽事最近五次交手（原主客隊與90分鐘比分）、近十場對手賽前 Elo 均值與明細、當季勝和負、攻防、場均與未扣分積分。均從部署模型的已核對賽果計算，資料截止日明示。
