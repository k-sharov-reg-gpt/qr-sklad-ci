from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_release_bundle.py"


class ReleaseBundleTests(unittest.TestCase):
    def make_repo(self, root: Path, *, locks: bool = True, unsafe: bool = False) -> str:
        files = {
            "QR_Sklad/qr_sklad_runtime/api.py": "def create_app(): return None\n",
            "QR_Sklad/qr_sklad_runtime/migrate.py": "def main(): return 0\n",
            "QR_Sklad/qr_sklad_runtime/worker.py": "def main(): return 0\n",
            "QR_Sklad/qr_sklad_integrations/moysklad.py": "# adapter\n",
            "QR_Sklad/qr_sklad_model.py": "# model\n",
            "QR_Sklad/openapi.yaml": "openapi: 3.1.0\n",
            "QR_Sklad/db/operations/least_privilege_roles.sql": "-- grants\n",
            "QR_Sklad/deploy/qr-sklad-api.service": "[Service]\n",
            "QR_Sklad/deploy/qr-sklad-worker.service": "[Service]\n",
            "QR_Sklad/deploy/api.env.example": "QR_SKLAD_DSN=REPLACE_ME\n",
            "QR_Sklad/web/package.json": '{"name":"qr-sklad-web"}\n',
            "QR_Sklad/web/index.html": "<html></html>\n",
            "QR_Sklad/web/src/main.tsx": "// main\n",
            "QR_Sklad/web/src/App.tsx": "// app\n",
            "QR_Sklad/web/public/icon.svg": "<svg/>\n",
            "QR_Sklad/web/tsconfig.json": "{}\n",
            "QR_Sklad/web/vite.config.ts": "export default {}\n",
            "QR_Sklad/requirements-runtime.txt": "gunicorn>=23,<24\n",
            "QR_Sklad/scripts/backup_postgres.sh": "#!/bin/sh\n",
            "QR_Sklad/scripts/restore_drill.sh": "#!/bin/sh\n",
        }
        for number in range(1, 36):
            files[f"QR_Sklad/db/migrations/{number:04d}_fixture.sql"] = "-- migration\n"
        if locks:
            files["QR_Sklad/requirements-runtime.lock"] = "gunicorn==23.0.0 \\\n    --hash=sha256:" + ("a" * 64) + "\n"
            files["QR_Sklad/requirements-test.lock"] = "pytest==8.4.2 \\\n    --hash=sha256:" + ("b" * 64) + "\n"
            files["QR_Sklad/web/package-lock.json"] = json.dumps({
                "name": "qr-sklad-web", "lockfileVersion": 3,
                "packages": {"": {"name": "qr-sklad-web"}},
            }) + "\n"
        if unsafe:
            files["QR_Sklad/deploy/private.env"] = "SHOULD_NOT_SHIP=1\n"
        for relative, content in files.items():
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=root, check=True)
        subprocess.run(["git", "config", "user.name", "Test"], cwd=root, check=True)
        subprocess.run(["git", "remote", "add", "origin", "git@github.com:k-sharov-reg-gpt/Project-Systems.git"], cwd=root, check=True)
        subprocess.run(["git", "add", "."], cwd=root, check=True)
        subprocess.run(["git", "commit", "-qm", "fixture"], cwd=root, check=True)
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()

    def run_builder(self, root: Path, sha: str, output: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--repo-root", str(root), "--expected-sha", sha, "--output-dir", str(output)],
            text=True, capture_output=True,
        )

    def test_build_is_deterministic_and_manifest_has_only_repo_slug(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            sha = self.make_repo(repo)
            out1, out2 = base / "out1", base / "out2"
            first = self.run_builder(repo, sha, out1)
            second = self.run_builder(repo, sha, out2)
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(second.returncode, 0, second.stderr)
            result1, result2 = json.loads(first.stdout), json.loads(second.stdout)
            self.assertEqual(result1["sha256"], result2["sha256"])
            manifest = json.loads(Path(result1["manifest"]).read_text(encoding="utf-8"))
            self.assertEqual(manifest["repository"], "k-sharov-reg-gpt/Project-Systems")
            self.assertEqual(manifest["release_tier"], "staging_candidate")
            self.assertFalse(manifest["production_approval"])
            self.assertEqual(manifest["commit_sha"], sha)
            self.assertEqual(hashlib.sha256(Path(result1["archive"]).read_bytes()).hexdigest(), result1["sha256"])
            with tarfile.open(result1["archive"], "r:gz") as archive:
                names = {member.name for member in archive.getmembers() if member.isfile()}
            self.assertIn("qr-sklad/QR_Sklad/qr_sklad_runtime/api.py", names)
            self.assertIn("qr-sklad/QR_Sklad/qr_sklad_runtime/migrate.py", names)
            self.assertNotIn("qr-sklad/QR_Sklad/tests/test_api_worker.py", names)
            self.assertFalse(any(name.startswith("qr-sklad/Sklad_Proekt/") for name in names))

    def test_missing_lockfiles_fail_closed_without_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            sha = self.make_repo(repo, locks=False)
            output = base / "out"
            result = self.run_builder(repo, sha, output)
            self.assertEqual(result.returncode, 3)
            self.assertIn("missing required dependency lockfile", result.stderr)
            self.assertFalse(output.exists())

    def test_dirty_worktree_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            sha = self.make_repo(repo)
            (repo / "untracked.txt").write_text("local data", encoding="utf-8")
            result = self.run_builder(repo, sha, base / "out")
            self.assertEqual(result.returncode, 3)
            self.assertIn("working tree is not clean", result.stderr)

    def test_secret_inside_allowlist_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            sha = self.make_repo(repo, unsafe=True)
            result = self.run_builder(repo, sha, base / "out")
            self.assertEqual(result.returncode, 3)
            self.assertIn("unsafe or unsupported file", result.stderr)

    def test_wrong_sha_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            self.make_repo(repo)
            result = self.run_builder(repo, "0" * 40, base / "out")
            self.assertEqual(result.returncode, 3)
            self.assertIn("HEAD mismatch", result.stderr)


if __name__ == "__main__":
    unittest.main()
