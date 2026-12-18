# V7.7 RC1 · Oracle Cloud Always Free

這個方案把前端、FastAPI 和模型放在同一個 HTTPS 網址。固定使用已測試的 Git 提交 `3bb867185b18acb107dbbbc510aad30286984009`。建置時重新下載真實資料、訓練、檢查隊徽並跑 smoke 測試。模型日期以建置時台北日期為準，來源有延遲，請查看 /api/update-status。首次公開的是獨立預覽站，沒有寫入既有 Neon 或連到 Render。個人紀錄、計數、發文及全站投票需要獨立的儲存設定，目前未啟用。

## 先檢查費用

1. 在 [Oracle Free Tier](https://signup.cloud.oracle.com/) 完成本人驗證。不要升級付費帳戶。確認首頁區域、免費資格與整個帳戶剩餘 [Always Free 配額](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)。只有試用金不符合本部署要求。
2. 預算為每月 NT$0。只執行一份 Stack，使用一台 VM.Standard.A1.Flex、1 OCPU、6 GB RAM、50 GB 平衡型開機磁碟、一個臨時公用 IPv4 和獨立 VCN。檢查既有主機、磁碟、網路用量與帳戶限制。程式檢查首頁區域及人工作出的額度確認，無法查證實際帳單。額度不足、無庫存、費用不明或需付款時停止。長期低使用率主機可能被 Oracle 回收。
3. 預設 SSH 關閉。需要日後管理時，在建立 VM 前於 Stack 設定 ssh_public_key（只填公鑰）和 admin_ipv4（管理端單一固定 IPv4）。只允許該位址的 TCP 22。公開僅允許 TCP 80、443。機密不應出現在 Terraform、user_data、原始碼或對話中。

## 建立計畫

從本目錄產生壓縮檔，或直接使用提供的 matchday-v77.zip。

```sh
zip -X matchday-v77.zip main.tf bootstrap.sh .terraform.lock.hcl __main__.py
```

在 [OCI Console](https://cloud.oracle.com/) 開啟 Cloud Shell，選 Upload 上傳 zip，在上傳目錄執行 `python3 matchday-v77.zip`。使用目前登入身分，預設為根區間。確認額度後輸入 FREE 才會建立 Stack 與 Plan。同名 Stack 已存在時停止，避免重複建立。無權在根區間建立資源時，可在 Resource Manager → Stacks → Create Stack 上傳同一個 zip，選指定區間和 Terraform 1.5.x，確認 free_capacity_confirmed 並取消自動 Apply，先做 Plan。兩種方法擇一。

## 驗收與上線

* 在首頁區域開啟 Resource Manager → Stacks → matchday-v77-free。第一次 Plan 預期只新增六項資源，包含 VCN、Internet Gateway、路由表、安全清單、子網和一台 VM。不得有修改或刪除。先確認 CI、費用與資源，通過驗收才對該 Plan 執行一次 Apply。若某個 AD 無庫存，在同一份未建好 VM 的 Stack 改 ad_number，再檢視新 Plan，無須建立第二份。
* Apply 成功後仍需等 cloud-init 建置完成。site_url 採用 ipify 查詢公網 IP、sslip.io 免費 DNS 與 Caddy 自動 HTTPS，受外部服務可用性和憑證額度影響。公用 IP 改變時網址也需要更新。勿在共享 DNS 測試站輸入敏感資料。
* 從外網確認首頁、/api/health、/api/ready 和 /api/preview-status。edition 應為 7.7-rc1，trained 應包含五大聯賽與 UCL。再用來源快照的對戰實測預測、名單與 /?view=tactics。確認手機 Safari 和 HTTPS 憑證後才發布連結。
* 若部署異常，透過有權限的主機管理通道檢查 /var/log/cloud-init-output.log、`sudo docker logs matchday-v77` 及 `sudo journalctl -u caddy`。Cloud Shell 計畫失敗則查看該 Stack 的 Job logs。不要盲目重跑 Apply。需要移除時僅對這份獨立 Stack 審閱 Destroy 的範圍，先備份再決定。

## 離線檢查

在倉庫根目錄執行 `python tests/test_oci_plan.py`，測試取消、阻擋重複建立與只送出 Plan。進入 deploy/oci 後執行 `bash -n bootstrap.sh`、`terraform fmt -check`、`terraform init -backend=false` 及 `terraform validate`。這些檢查不驗證 OCI 權限、費用、容量或網址。
