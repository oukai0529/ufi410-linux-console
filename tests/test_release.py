"""Run publication checks only in disposable repositories, without real credentials."""
import json
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import release
from deploy_ufi_manager import build_tar_bytes, install_command


class DeploymentTests(unittest.TestCase):
    def test_upload_failure_and_local_automation_preservation(self):
        git_bash = Path("C:/Program Files/Git/bin/bash.exe")
        shell = str(git_bash) if os.name == "nt" and git_bash.exists() else shutil.which("bash")
        if not shell:
            self.skipTest("Bash required for testing device-side staging")
        payload = build_tar_bytes()
        # Run only the staging block. Redirect all device paths to a temporary folder.
        script, marker, _ = install_command(payload).partition("\nsync\n")
        self.assertTrue(marker)
        for prefix in ("/var/", "/opt/", "/etc/", "/tmp/", '"/$'):
            script = script.replace(prefix, prefix.replace("/", "./", 1))
        with tempfile.TemporaryDirectory() as d:
            work = Path(d)
            (work / "tmp").mkdir()
            readme = work / "opt/ufi-automations/README.md"
            readme.parent.mkdir(parents=True)
            readme.write_text("local custom file")
            cmd = [shell, "--noprofile", "--norc", "-c", script]
            corrupt = subprocess.run(cmd, input=payload[:-30], cwd=d, capture_output=True, timeout=30)
            self.assertNotEqual(corrupt.returncode, 0)
            self.assertFalse((work / "opt/ufi-manager").exists())
            good = subprocess.run(cmd, input=payload, cwd=d, capture_output=True, timeout=30)
            self.assertEqual(good.returncode, 0, good.stderr)
            with tarfile.open(fileobj=io.BytesIO(payload)) as tf:
                for f in tf:
                    target = work / f.name
                    if target != readme:
                        self.assertEqual(target.read_bytes(), tf.extractfile(f).read())
            self.assertEqual(readme.read_text(), "local custom file")
            self.assertFalse(list((work / "tmp").iterdir()))


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rules = self.root / "private.json"
        self.rules.write_text(json.dumps([["demo", r"fixture\+marker", False]]))
        override = patch.multiple(release, ROOT=self.root, PRIVATE_PATTERNS=self.rules)
        override.start()
        self.addCleanup(override.stop)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgSign", "false")
        self.git("config", "tag.gpgSign", "false")

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)

    def commit(self, text):
        (self.root / "example.txt").write_text(text, encoding="utf-8")
        self.git("add", "example.txt")
        self.git("commit", "-qm", "test")

    def test_removed_match_in_history_and_redacted_output(self):
        self.commit("fixture+marker")
        self.commit("safe")
        self.assertEqual(release.audit_tree(), [])
        errors = release.audit_history("HEAD")
        self.assertEqual(len(errors), 1)
        self.assertIn("[SECRET] blob", errors[0])
        self.assertNotIn("fixture", errors[0])

    def test_rule_source_and_tag_metadata(self):
        self.commit("safe")
        self.assertEqual(release.audit_history("HEAD"), [])
        self.git("tag", "-a", "v0.0.1", "-m", "fixture+marker")
        self.assertIn("[SECRET] tag", release.audit_history("HEAD", "--tags")[0])
        self.commit(r"fixture\+marker")
        self.assertIn("local rule source", release.audit_tree()[0])

    def test_credential_not_in_git_arguments_or_remote_url(self):
        self.git("remote", "add", "origin", "https://github.com/example/fixture.git")
        with patch.object(release, "read_token", return_value="fixture-marker"):
            cmd, env = release.github_git()
            self.assertNotIn("fixture-marker", " ".join(cmd))
            self.assertNotIn(env["UFI_GIT_AUTH"], " ".join(cmd))
            self.git("remote", "set-url", "origin", "https://example.invalid/fixture.git")
            with self.assertRaises(RuntimeError):
                release.github_git()


if __name__ == "__main__":
    unittest.main()
