"""Exercise promotion and recovery with local Git remotes and offline Actions results."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "tinkernorth-stable-promote.py"
spec = importlib.util.spec_from_file_location("stable_promote", SCRIPT)
promote = importlib.util.module_from_spec(spec)
spec.loader.exec_module(promote)


def git(*args):
    return subprocess.check_output(["git", *map(str, args)], text=True, stderr=subprocess.PIPE).strip()


class PromotionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.origin = self.root / "origin.git"
        upstream = self.root / "upstream.git"
        self.tester = self.root / "tester"
        old_cwd = Path.cwd()
        self.addCleanup(os.chdir, old_cwd)
        git("init", "--bare", self.origin)
        git("init", "--bare", upstream)
        git("init", "-b", "tinkernorth-android", self.tester)
        os.chdir(self.tester)
        git("config", "user.name", "Test")
        git("config", "user.email", "test@example.invalid")
        git("config", "commit.gpgSign", "false")
        Path("package.json").write_text(json.dumps({"version": "1.0.0"}))
        git("add", ".")
        git("commit", "-m", "common ancestor")
        self.old = git("rev-parse", "HEAD")
        Path("fork-only").write_text("fork")
        git("add", ".")
        git("commit", "-m", "fork change")
        base = git("rev-parse", "HEAD")
        git("push", self.origin, promote.BRANCH)
        git("switch", "-c", "upstream", self.old)
        Path("package.json").write_text(json.dumps({"version": "2.0.0"}))
        git("add", ".")
        git("commit", "-m", "new version")
        upstream_sha = git("rev-parse", "HEAD")
        git("push", upstream, "HEAD:refs/tags/v2.0.0")
        git("switch", "tinkernorth-android")
        git("merge", "--no-edit", "upstream")
        candidate = git("rev-parse", "HEAD")
        git("bundle", "create", self.root / "stable-candidate.bundle", promote.BRANCH, "^" + base)
        checkout = self.root / "controller"
        git("clone", "-b", "tinkernorth-android", self.origin, checkout)
        os.chdir(checkout)
        p = patch.multiple(promote, FORK_URL=str(self.origin), PUSH_URL=str(self.origin), UPSTREAM_URL=str(upstream))
        p.start()
        self.addCleanup(p.stop)
        p = patch.object(promote, "api", return_value={"tag_name": "v2.0.0", "draft": False, "prerelease": False})
        self.api = p.start()
        self.addCleanup(p.stop)
        self.env = dict(os.environ, MODE="release", VERSION="2.0.0", CODE="2", BASE=base, CANDIDATE=candidate,
                        UPSTREAM_SHA=upstream_sha, RELEASE_TAG="android-v2.0.0-2", RUNNER_TEMP=str(self.root),
                        GITHUB_REPOSITORY=promote.FORK, GITHUB_REPOSITORY_ID="123")

    def verify(self, mode="release"):
        promote.verify_candidate(self.env, mode, self.env["VERSION"])

    def test_release_and_resume_on_advanced_branch(self):
        self.assertEqual(promote.validate_inputs(self.env), ("release", "2.0.0"))
        self.verify()
        promote.push_candidate(self.env)
        self.assertIsNone(promote.remote_tag("v2.0.0"))
        candidate = self.env["CANDIDATE"]
        self.assertEqual(git("--git-dir", self.origin, "rev-parse", promote.BRANCH), candidate)
        self.assertEqual(promote.remote_tag(self.env["RELEASE_TAG"]), candidate)
        git("-C", self.tester, "commit", "--allow-empty", "-m", "another fork change")
        git("-C", self.tester, "push", self.origin, promote.BRANCH)
        self.verify("resume")
        promote.confirm_version(self.env, "2.0.0")
        promote.confirm_version(self.env, "2.0.0")
        self.assertEqual(promote.remote_tag("v2.0.0"), candidate)

    def test_atomic_push_rejects_concurrent_rewind(self):
        self.verify()
        git("--git-dir", self.origin, "update-ref", promote.BRANCH, self.old)
        with self.assertRaises(subprocess.CalledProcessError):
            promote.push_candidate(self.env)
        self.assertIsNone(promote.remote_tag(self.env["RELEASE_TAG"]))
        self.assertEqual(git("--git-dir", self.origin, "rev-parse", promote.BRANCH), self.old)

    def test_concurrent_check_reserving_code_stops_release(self):
        self.verify()
        git("--git-dir", self.origin, "update-ref", "refs/tags/android-check-v1.1.0-2", self.old)
        with self.assertRaisesRegex(promote.PromotionError, "version code"):
            promote.push_candidate(self.env)
        self.assertIsNone(promote.remote_tag(self.env["RELEASE_TAG"]))

    def test_existing_version_alias_is_never_replaced(self):
        self.verify()
        promote.push_candidate(self.env)
        git("--git-dir", self.origin, "update-ref", "refs/tags/v2.0.0", self.old)
        with self.assertRaisesRegex(promote.PromotionError, "different commit"):
            promote.confirm_version(self.env, "2.0.0")
        self.assertEqual(promote.remote_tag("v2.0.0"), self.old)

    def test_failed_play_leaves_only_build_tag(self):
        with patch.dict(os.environ, self.env), patch.object(promote, "wait_for_play", side_effect=promote.PromotionError):
            with self.assertRaises(promote.PromotionError):
                promote.main()
        self.assertEqual(promote.remote_tag(self.env["RELEASE_TAG"]), self.env["CANDIDATE"])
        self.assertIsNone(promote.remote_tag("v2.0.0"))

    def test_tag_references_must_match_tested_official_release(self):
        self.api.return_value["prerelease"] = True
        with self.assertRaisesRegex(promote.PromotionError, "stable release"):
            self.verify()
        self.api.return_value["prerelease"] = False
        self.env["UPSTREAM_SHA"] = self.old
        with self.assertRaisesRegex(promote.PromotionError, "upstream tag changed"):
            self.verify()


class PlayWorkflowTest(unittest.TestCase):
    env = {"CANDIDATE": "a" * 40, "RELEASE_TAG": "android-v2.0.0-2", "GITHUB_REPOSITORY_ID": "123"}
    success = {"id": 5, "html_url": "https://example.invalid/5", "status": "completed", "conclusion": "success",
               "run_attempt": 2}

    def test_matching_run_must_be_from_exact_repository_workflow_sha_and_ref(self):
        correct = {"head_sha": self.env["CANDIDATE"], "head_branch": self.env["RELEASE_TAG"], "event": "push",
                   "path": promote.WORKFLOW, "repository": {"id": 123}, "head_repository": {"id": 123}}
        for key, incorrect in (("head_sha", "b" * 40), ("head_branch", "other"), ("event", "workflow_dispatch"),
                               ("path", "other"), ("repository", {"id": 999}), ("head_repository", None)):
            with self.subTest(key=key), patch.object(promote, "api", return_value={"workflow_runs": [
                    dict(correct, **{key: incorrect}, id=1), dict(correct, id=2)]}):
                self.assertEqual(promote.release_run(self.env)["id"], 2)

    def test_only_first_failed_attempt_retries_on_resume(self):
        failed = dict(self.success, conclusion="failure", run_attempt=1)
        with patch.object(promote, "release_run", side_effect=[failed, failed, self.success]), \
                patch.object(promote, "completed_upload", return_value=True), \
                patch.object(promote.time, "sleep"), patch.object(promote, "command") as command:
            promote.wait_for_play(self.env, "resume")
            command.assert_called_once_with("gh", "run", "rerun", "5", "--failed", "--repo", promote.FORK)
        for mode, attempt in (("release", 1), ("resume", 2)):
            with self.subTest(mode=mode), patch.object(promote, "release_run", return_value=dict(failed, run_attempt=attempt)), \
                    patch.object(promote, "command") as command, self.assertRaises(promote.PromotionError):
                promote.wait_for_play(self.env, mode)
            command.assert_not_called()

    def test_success_requires_actual_upload_step(self):
        with patch.object(promote, "release_run", return_value=self.success), patch.object(promote, "api",
                return_value={"jobs": [{"name": promote.PLAY_JOB, "conclusion": "success", "steps": [
                    {"name": promote.PLAY_STEP, "conclusion": "skipped"}]}]}), self.assertRaises(promote.PromotionError):
            promote.wait_for_play(self.env, "resume")


if __name__ == "__main__":
    unittest.main()
