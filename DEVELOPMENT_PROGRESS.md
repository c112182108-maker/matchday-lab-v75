# Matchday Lab Research V7.5 開發與驗證紀錄

截至 2026-12-01（台北時間），基準提交為 `7a2c85f81f9816a5ebaf939cae242381480ce327`。所有程式、測試與部署設定都在 `matchday-lab-v75`。

## 7.5.14 補齊球隊隊徽

確認正式站先前只有 30 支球隊有隊徽。補入 81 張經球隊名稱與來源頁核對的 PNG，五大聯賽與歐冠目前 111 支不同球隊均有隊徽。沿用 28 張 Wikimedia Commons 圖檔和 2 張使用者提供圖檔。新增圖檔由網站直接提供，依條款在頁尾、README 和逐隊來源 API 標註。 [隊徽來源 football-logos.cc](https://football-logos.cc/) · [使用條款](https://football-logos.cc/license/)

本機通過 111 張圖檔及來源檢查、12 項整合測試與 Chromium 瀏覽器測試。瀏覽器逐張請求圖檔，檢查六項賽事積分榜，並在 390 像素寬度驗證 Chelsea 和 Manchester City 的顯示、Tier List 和圖檔錯誤時的縮寫。賽季球隊清單異動時需核對並更新快照。

PR #14 的容器與瀏覽器檢查通過。更新已上線至 Matchday Lab 的獨立免費 Render 服務。公開站的 111 個圖檔通過雜湊比對，各賽事球隊與積分榜名單都有對應圖檔。也在 390 像素觸控版面確認主客隊和積分榜的隊徽，並用真實英超及歐冠賽程跑通六模型預測。 [隊徽提交與測試](https://github.com/c112182108-maker/matchday-lab-v75/pull/14) · [Render 公開站](https://matchday-lab-v75-research.onrender.com/)

Vercel 的預設建置缺少模型檔。嘗試在建置時訓練並將 18 個產物包入後，公開站可以讀取回測和積分榜，但球隊 API 仍因模型載入失敗回傳 503，無法存取受保護的執行記錄以確認細節。之後試用 API rewrite，確認實際發布只轉送讀取請求，預測 POST 仍進入 Vercel 函式。採用 307 將舊 Vercel 連結導向已驗證的 Matchday Lab Render 站，讓瀏覽器從同一服務載入圖檔和使用 API。 [Vercel 模型打包測試](https://github.com/c112182108-maker/matchday-lab-v75/pull/15) · [API 轉送測試](https://github.com/c112182108-maker/matchday-lab-v75/pull/16) · [Vercel 重新導向說明](https://vercel.com/docs/redirects)

上線檢查確認萬用路徑能導向 API 與圖檔連結，首頁使用獨立的 `/` 規則。 [舊連結導向](https://github.com/c112182108-maker/matchday-lab-v75/pull/17)

## 7.5.3 新增近期賽果

透過具修訂版本和 CC BY-SA 4.0 標示的維基百科賽果，新增西甲 70 場、義甲 80 場、法甲 63 場。新截止日期為西甲和義甲 2026-11-30、法甲 2026-11-29。重疊比分與比賽日期逐場比對，最新賽果經聯賽官方資料抽查。 [西甲賽報](https://www.laliga.com/es-EG/partido/temporada-2026-2027-laliga-ea-sports-rcd-espanyol-de-barcelona-getafe-cf-14) · [義甲賽報](https://www.legaseriea.it/serie-a/news/lecce-atalanta-1-2-bergamaschi-corsari-al-via-del-mare) · [法甲賽報](https://ligue1.com/fr/articles/l1_article_6146-j12-les-enseignements-du-week-end-ligue-1-2026-2027)

部署訓練涵蓋 16,092 場真實賽果，獨立回測沿用固定歷史資料。資料來源有明確取樣時間，更新時需檢視來源版本及衝突後重新部署。

## 7.5.2 近期資料補充

| 賽事 | 新增實際賽果 | 預測資料截至 |
| --- | ---: | --- |
| 英超 | 70 | 2026-11-29 |
| 德甲 | 63 | 2026-11-29 |
| 歐冠 | 90 | 2026-11-25 |

新增 223 場後，部署模型使用 15,879 場賽果。六項賽事的驗證、測試、選模結果及樣本數，已逐項比對與 7.5.1 完全一致。新快照選用 [OpenLigaDB 資料（ODbL 1.0）](https://www.openligadb.de/en/license)，並用 [英超](https://www.premierleague.com/en/news/4777612/what-we-learned-from-the-weekends-matches)、[德甲](https://www.bundesliga.com/en/bundesliga/news/borussia-dortmund-bayer-leverkusen-match-report-highlights-matchday-11-40220) 和 [UEFA](https://www.uefa.com/uefachampionsleague/news/02a8-2174c9e9019d-f909a77bd77a-1000--202627-champions-league-all-the-league-phase-fixtures-and-results/) 官方賽果抽查。OpenLigaDB 與原快照重疊的比分發現一處差異，已保留官方確認的 Bournemouth–Brentford 2–2。 [英超官方賽報](https://www.premierleague.com/en/news/4715192/bournemouth-2-brentford-2-schades-brace-secures-draw-on-south-coast)

6 項真實資料整合測試與 Chromium 測試通過，包含目前歐冠賽程的選擇及六模型預測。介面顯示部署與回測各自的資料截止日。

## 完成與驗證

| 階段 | 結果 |
| --- | --- |
| 原型盤點 | 原型整合測試可執行。查明原有 Elo 只作為特徵、歐冠無下載器、局部訓練失敗仍可能回傳成功。保留 FastAPI、資料結構、目錄與主要介面，擴充原有流程。 |
| 資料 | 下載並驗證 53 個 CC0 賽季快照。納入五大聯賽及歐冠 2018/19–2025/26，另加入五大聯賽可用的 2026/27 賽果。西甲及義甲的 2024/25 各補齊 10 場。只納入有 90 分鐘比分的完賽紀錄。 |
| 時序模型 | 已訓練 Poisson、Dixon-Coles、Elo、XGBoost、LightGBM 和 Ensemble，依驗證比分 Log Loss 選模。測試以即時可知的歷史重播特徵執行。截斷真實賽果後，先前特徵完全相同。 |
| 球員與傷停 | ESPN 球隊／名單連結、獲授權 ESPN 檔案轉換、球員統計及可附來源的單場傷停快照。前端保留手動權重及情境分析。 |
| 平台 | 提供兩組歷史比較、選模標示、比分熱力圖、近期戰績、Elo、主客場表現與賽程密集度。實測 Chrome 版面、快照賽程、分析及紀錄保存流程。 |
| 紀錄 | SQLite 和 PostgreSQL 均以 2026-08-22 Everton 2–0 Crystal Palace 的真實紀錄重播測試。驗證賽前保存、重複拒絕、資料更新後結算、人工來源和權杖。 [英超官方賽報](https://www.premierleague.com/en/news/4693877/blues-see-off-palace-to-start-season-in-style) |
| 部署 | Docker 建置下載、訓練並通過 5 項整合測試。容器啟動、六項賽事讀取及真實賽程預測通過。容器程序峰值 RSS 約 171 MiB，12 次本地暖機後請求中位數約 8 ms。測試環境的 rootless Docker 無 cgroups，免費主機的 CPU 配額未在本機重現。 |

## 真實資料回測

以下為「驗證集選定模型」在各項賽事獨立測試集的表現。六項都選中 Ensemble。模型完整比較可從網頁或 `/api/backtest?league=EPL` 等端點查看，原始資料的固定網址、雜湊與缺漏亦在報告內。

| 賽事 | 來源賽果 | 訓練／驗證／測試 | 測試起點 | 勝和負 | 精確比分 | 前五比分 | 比分 Log Loss | 勝和負 Log Loss |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 英超 | 3,090 | 2,057 / 468 / 456 | 2025-05-02 | 48.46% | 11.18% | 47.59% | 2.920 | 1.038 |
| 西甲 | 3,109 | 2,134 / 443 / 412 | 2025-08-27 | 50.24% | 16.26% | 51.94% | 2.843 | 0.984 |
| 義甲 | 3,090 | 2,144 / 405 / 418 | 2025-08-25 | 52.63% | 11.48% | 53.83% | 2.776 | 0.989 |
| 德甲 | 2,484 | 1,646 / 361 / 360 | 2025-05-02 | 53.06% | 8.89% | 39.44% | 3.128 | 0.984 |
| 法甲 | 2,761 | 1,917 / 358 / 370 | 2025-04-26 | 49.46% | 11.62% | 46.22% | 3.033 | 1.001 |
| 歐冠 | 1,122 | 576 / 168 / 173 | 2025-05-07 | 53.18% | 6.94% | 35.84% | 3.327 | 0.962 |

合計 15,656 場已結束賽事，2,189 場獨立測試。按測試場次加權，勝和負 50.89%、精確比分 11.56%、前五比分 47.10%、比分 Log Loss 2.964、勝和負 Log Loss 0.997。樣本數按可用賽日分割，因此每個區間的比賽筆數不必等比。升班隊或新參賽隊在樣本不足時會跳過。2025/26 歐冠決賽以 90 分鐘 1–1 入庫，點球不計入比分。 [UEFA 賽果](https://www.uefa.com/uefachampionsleague/match/2047742--paris-saint-germain-vs-arsenal/)

## 尚待補足

- 法甲 2019/20 賽季提前結束。2025/26 Nantes–Toulouse 中止且來源無最終 90 分鐘比分，未列入訓練。 [法甲公告](https://ligue1.com/fr/articles/l1_article_5119-j34-nantes-toulouse-definitivement-arrete)
- 目前無適用於此部署的 ESPN 自動擷取授權，亦無已驗證可免費公開發布的全面傷停資料。介面允許操作員匯入有權使用的名單、能力統計和傷停來源。歷史球員與傷停沒有足夠資料可訓練、校準及回測，因此缺席調整只做獨立情境分析。 [Disney／ESPN 條款](https://disneytermsofuse.com/english/)
- 這次驗證到本機容器。正式網址須在獨立 Render 與 Neon 帳戶資源中配置。免費政策及限制以各平台公告為準。 [Render Free](https://render.com/docs/free) · [Neon Free](https://neon.com/pricing)

## V7.6 Tactical Edition — Phase 0（2026-12-01）

本次從 main 的 `417f487` 開始。該提交包含 V7.5.13 左側導覽（`da8a1dd`）、後續隊徽及舊網址修正。開始前 GitHub 沒有開啟的 PR，也沒有同名 V7.6 分支。沿用現有 FastAPI、靜態前端、名單來源及預測引擎。前端版本與模型報告版本分開管理。

| 基準 | 實測結果 |
| --- | --- |
| main CI | container 與 smoke 通過。[工作流程](https://github.com/c112182108-maker/matchday-lab-v75/actions/runs/46593763405) |
| 本機既有模型與圖檔 | 六項賽事可載入，`python verify_crests.py` 驗證 111/111 張隊徽 |
| 本機回歸 | `python tests/smoke.py` 通過 12 項，`python tests/browser.py` 通過既有 Chromium 流程。使用暫存資料目錄及既有瀏覽器測試伺服器。該伺服器提供的測試名單僅用於 UI 回歸。 |
| 指定正式站 | 唯讀檢查 `https://matchday-lab-v75-research-2k8t.onrender.com/api/ready`，HTTP 200、模型版本 7.5.9、六項賽事就緒。此檢查只涵蓋既有站。 |

Phase 1 在 `feature/v76-tactical-edition` 建立雙方球場、位置與手機導覽。Phase 2 核對球員與傷停，Phase 3 擴充拖曳、替補、客製陣型、球員卡與戰術控制，Phase 4 實作 PWA 與保存，Phase 5 查核 StatsBomb 資料及事件視覺化，Phase 6 以時序回測驗證戰術引擎與比分矩陣。各階段以 PR 留下測試結果，驗收後才合併。Phase 7 的目標為 workspace `tea-dc7200m7bikc73clqi9g` 的服務 `srv-dc724bq9lscs739og8i0`。本階段無部署。

## V7.6 Tactical Edition — Phase 1（2026-12-01）

Phase 0 CI 的 container、smoke 均通過。[Phase 0 PR #19](https://github.com/c112182108-maker/matchday-lab-v75/pull/19) · [CI 結果](https://github.com/c112182108-maker/matchday-lab-v75/actions/runs/46595780694)

「陣容戰術板」沿用預測頁的聯賽、主客隊及比賽日期。每隊可獨立選用 16 種預設陣型，點選 11 個位置中的任一個，從該隊來源名單指派或清空球員。初始陣容留白，圖上角色為手動草稿。同一球員只能佔該隊一個位置。切換頁面保留草稿，更換對戰或日期即重設。桌面沿用左側導覽，手機使用固定底部導覽。

| 檢查 | 本機結果 |
| --- | --- |
| 真實來源及畫面 | 以一般 FastAPI 服務及 390px 觸控瀏覽器讀取兩隊名單。阿森納 23 人，切爾西 30 人。分別手動安排 David Raya 與 Emiliano Martínez 並核對球場顯示。[阿森納修訂來源](https://en.wikipedia.org/w/index.php?oldid=1388570371) · [切爾西修訂來源](https://en.wikipedia.org/w/index.php?oldid=1388357403) |
| UI 回歸 | Chromium 逐一切換 16 種陣型，各有 11 個位置。驗證主客隊獨立、同隊重複安排限制、切頁保存、更換對戰清除、名單失敗時顯示資料不足。375／390／430px 均無頁面橫向溢出，底部導覽與位置按鈕可操作。 |
| V7.5 回歸 | 12 項整合測試、111 個隊徽、既有瀏覽器流程及兩個前端腳本的語法檢查均通過。 |

Phase 1 的 GitHub CI 隨 PR 執行。正式站維持 V7.5，尚待分階段驗收。跨次使用的儲存、拖曳交換、自訂陣型、雙向傷停、事件圖與戰術模型依後續階段實作。Phase 1 的手動佈陣只存在頁面記憶體中。

### Phase 1 驗收修正

依驗收回饋縮小附在球隊名稱旁的隊徽。一般位置的圖像框為 18 × 18px，比分選隊與結果的圖像框在桌面為 30 × 30px、手機為 26 × 26px。所有圖像在各自框內等比例縮放，圖檔與來源不變。

「比分預測」新增戰術板按鈕，`/?view=tactics` 可直接進入。主客隊球場加入禁區和球門區標線。Chromium 回歸已驗證桌面與手機的隊徽框、置中、圖片載入失敗、戰術板直達、雙方球場和 375／390／430px 操作。以 Cloud Runtime 的獨立開發服務供驗收。指定 Render 網址仍須依各階段的驗收與部署順序發布。

### V7.7 RC1 · Oracle Cloud 部署準備

以發行提交 3bb8671 建立獨立部署分支。[部署流程](deploy/oci/README.md) 使用 OCI Resource Manager，預設不執行 Apply，不讀取 Render 或 Neon 機密。

* 本機 x86_64 Docker 建置完成，六個賽事訓練、111/111 隊徽與 13/13 smoke 測試通過。以來源快照 AFC Bournemouth 對 Coventry City FC 呼叫預測，六個模型均有回應。未連接個人紀錄資料庫。
* 在本機容器掛入測試網路的 CA 後可取得兩隊名單快照。Chromium 375、390、430px 驗證兩個球場與 22 個位置，首頁、預覽、球隊、角色頁無橫向溢出。尚未實機測 iPhone。
* Python 3.12 ARM64 套件解析、Terraform 1.5.7 validate 與 fmt、Bash 語法、三項離線部署流程測試通過。尚未驗證 ARM 主機執行、帳戶免費額度、OCI Plan / Apply、公開 HTTPS 與線上資料庫。GitHub CI 以 PR 即時結果為準。
