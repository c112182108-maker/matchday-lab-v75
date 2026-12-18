"""Offline CLI tests. No cloud credentials, VM or changes to an OCI tenancy."""
import json
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1] / "deploy" / "oci"


class TestPlan(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.archive = Path(tmp.name) / "matchday-v77.zip"
        with ZipFile(self.archive, "w") as z:
            for name in ["__main__.py", "bootstrap.sh", "main.tf", ".terraform.lock.hcl"]:
                z.write(ROOT / name, name)
        self.commands = []
        self.stacks = []

    def cli(self, args, **kwargs):
        self.commands.append(args)
        outputs = {
            ("iam", "region-subscription", "list"): [
                {"is-home-region": False},
                {"is-home-region": True, "region-name": "home"}],
            ("iam", "compartment", "list"): [{"id": "ocid1.tenancy.oc1..root"}],
            ("resource-manager", "stack", "list"): self.stacks,
            ("resource-manager", "stack", "create"): {"id": "new-stack"},
            ("resource-manager", "job", "create-plan-job"): {"lifecycle-state": "ACCEPTED"}
        }
        from subprocess import CompletedProcess
        return CompletedProcess(args, 0, stdout=json.dumps({"data": outputs[tuple(args[1:4])]}))

    def invoke(self, answer):
        with patch("subprocess.run", self.cli), patch("builtins.input", return_value=answer), \
             patch.object(sys, "argv", [str(self.archive)]):
            runpy.run_path(str(self.archive), run_name="__main__")

    def test_no_confirmation(self):
        with self.assertRaisesRegex(SystemExit, "未建立"):
            self.invoke("")
        self.assertEqual(len(self.commands), 3)

    def test_duplicate(self):
        self.stacks.append({"lifecycle-state": "ACTIVE"})
        with self.assertRaisesRegex(SystemExit, "同名"):
            self.invoke("FREE")
        self.assertEqual(len(self.commands), 3)

    def test_only_plan_in_home_region(self):
        self.invoke("FREE")
        self.assertEqual(len(self.commands), 5)
        for args in self.commands[2:]:
            self.assertEqual(args[args.index("--region") + 1], "home")
        self.assertEqual(self.commands[-1][3], "create-plan-job")
        self.assertIn("new-stack", self.commands[-1])


if __name__ == "__main__":
    unittest.main()
