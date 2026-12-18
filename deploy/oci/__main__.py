"""Run the uploaded archive with python3 in OCI Cloud Shell. Never auto-apply."""
import json
from pathlib import Path
import subprocess
import sys
import zipfile

NAME = "matchday-v77-free"


def oci(*args):
    result = subprocess.run(["oci", *args, "--output", "json"], check=True,
                            stdout=subprocess.PIPE, universal_newlines=True)
    return json.loads(result.stdout)["data"]


def main():
    archive = Path(sys.argv[0]).resolve()
    if not zipfile.is_zipfile(str(archive)):
        sys.exit("請在 OCI Cloud Shell 直接執行 python3 matchday-v77.zip")
    regions = oci("iam", "region-subscription", "list", "--all")
    home, = [region for region in regions if region["is-home-region"]]
    # The IAM region subscription response does not identify its tenancy.
    compartments = oci("iam", "compartment", "list", "--include-root", "--all")
    roots = [c["id"] for c in compartments if c["id"].startswith("ocid1.tenancy.")]
    if len(roots) != 1:
        sys.exit("無法確認唯一的根區間，未建立資源。")
    tenancy = roots[0]
    region = home["region-name"]
    scope = ["--region", region, "--compartment-id", tenancy]
    stacks = oci("resource-manager", "stack", "list", *scope, "--all",
                 "--display-name", NAME)
    if isinstance(stacks, dict):
        stacks = stacks["items"]
    if any(s["lifecycle-state"] != "DELETED" for s in stacks):
        sys.exit("已存在同名 Stack，請到 Resource Manager 檢查，避免重複部署。")
    print("首頁區域", region, "，使用根區間。只建立 Stack 並執行 Plan，不會執行 Apply。")
    print("請確認是免費帳戶，尚有 Always Free A1 1 OCPU、6 GB RAM、50 GB 開機磁碟額度。")
    if input("已確認請輸入 FREE，未確認請按 Enter 離開 > ").strip() != "FREE":
        sys.exit("已停止，未建立資源。")
    variables = dict(tenancy_ocid=tenancy, compartment_ocid=tenancy,
                     region=region, free_capacity_confirmed="true")
    stack = oci("resource-manager", "stack", "create", *scope, "--display-name", NAME,
                "--terraform-version", "1.5.x", "--config-source", str(archive),
                "--variables", json.dumps(variables))
    print("Stack 已建立，請在 Resource Manager → Stacks 查看", NAME)
    job = oci("resource-manager", "job", "create-plan-job", "--region", region,
              "--stack-id", stack["id"])
    print("Plan", job["lifecycle-state"], "。請先查看計畫和費用，尚未建立主機。")


if __name__ == "__main__":
    main()
