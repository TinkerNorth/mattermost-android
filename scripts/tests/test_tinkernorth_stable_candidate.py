"""Offline release lifecycle tests with independent upstream and fork Git histories."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "tinkernorth-stable-candidate.py"
spec = importlib.util.spec_from_file_location("stable_candidate", SCRIPT)
candidate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(candidate)


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True, stderr=subprocess.PIPE).strip()


def write(repo, file, value):
    path = repo / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value)


def set_version(repo, version, code):
    write(repo, "package.json", json.dumps({"version": version}))
    write(repo, "android/app/build.gradle", f'versionCode {code}\nversionName "{version}"\n')


def save(repo, title):
    git(repo, "add", ".")
    git(repo, "commit", "-qm", title)
    return git(repo, "rev-parse", "HEAD")


class StableCandidateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.upstream = self.work / "upstream"
        self.fork = self.work / "fork"
        initial = Path.cwd()
        self.addCleanup(os.chdir, initial)
        for repo in (self.upstream, self.fork):
            repo.mkdir()
            git(repo, "init", "-q", "-b", "main")
            git(repo, "config", "user.name", "Nightly Test")
            git(repo, "config", "user.email", "nightly@example.invalid")
            git(repo, "config", "commit.gpgSign", "false")
        set_version(self.upstream, "2.46.2", 841)
        write(self.upstream, "feature.js", "original\n")
        write(self.upstream, ".github/workflows/build.yml", "old\n")
        self.old_up = save(self.upstream, "old release")
        git(self.upstream, "tag", "v2.46.2")
        git(self.fork, "fetch", "-q", str(self.upstream), "refs/tags/v2.46.2")
        git(self.fork, "checkout", "-qb", "tinkernorth-android", "FETCH_HEAD")
        git(self.fork, "remote", "add", "origin", str(self.fork))
        write(self.fork, "branding.js", "private fork branding\n")
        write(self.fork, ".github/workflows/build.yml", "trusted workflow\n")
        write(self.fork, ".github/actions/existing/action.yml", "trusted action\n")
        write(self.fork, "scripts/tinkernorth-release.sh", "trusted automation\n")
        self.shipping = save(self.fork, "fork overlay")
        git(self.fork, "tag", "android-v2.46.2-843")
        git(self.fork, "tag", "v2.46.2")
        set_version(self.upstream, "2.47.0", 842)
        write(self.upstream, "feature.js", "upstream feature\n")
        write(self.upstream, ".github/workflows/build.yml", "different workflow\n")
        write(self.upstream, ".github/workflows/new.yml", "untrusted workflow\n")
        write(self.upstream, ".github/actions/new/action.yml", "untrusted action\n")
        write(self.upstream, "scripts/tinkernorth-release.sh", "untrusted replacement\n")
        self.new_up = save(self.upstream, "new release")
        git(self.upstream, "tag", "v2.47.0")
        os.chdir(self.fork)

    def run_candidate(self, version="2.47.0"):
        return candidate.prepare(version, self.work, str(self.upstream))

    def test_candidate_contains_only_the_expected_overlay_and_parents(self):
        git(self.fork, "tag", "android-check-v2.46.2-846", self.shipping)
        result = self.run_candidate()
        self.assertEqual((result["mode"], result["tag"]), ("release", "android-v2.47.0-847"))
        sha = result["candidate"]
        self.assertEqual(git(self.fork, "show", "-s", "--format=%P", sha), self.shipping + " " + self.new_up)
        self.assertEqual(git(self.fork, "show", sha + ":feature.js"), "upstream feature")
        self.assertEqual(git(self.fork, "show", sha + ":branding.js"), "private fork branding")
        self.assertEqual(git(self.fork, "diff", "--name-only", self.shipping, sha, "--", *candidate.CONTROLS), "")
        self.assertEqual(git(self.fork, "rev-parse", "HEAD"), self.shipping)
        self.assertEqual(git(self.fork, "bundle", "list-heads", str(self.work / "stable-candidate.bundle")),
                         f"{sha} {candidate.TESTED_REF}")

    def test_pending_release_resumes_before_newer_upstream_or_private_rebuild(self):
        selected = self.run_candidate()
        git(self.fork, "merge", "--ff-only", selected["candidate"])
        git(self.fork, "tag", selected["tag"])
        write(self.fork, "local-fix.js", "private rebuild")
        private = save(self.fork, "later fork work")
        git(self.fork, "tag", "android-v2.47.0-845", private)
        set_version(self.upstream, "2.48.0", 846)
        save(self.upstream, "another stable release")
        git(self.upstream, "tag", "v2.48.0")
        resumed = self.run_candidate("2.48.0")
        self.assertEqual((resumed["mode"], resumed["version"], resumed["candidate"], resumed["base"], resumed["tag"]),
                         ("resume", "2.47.0", selected["candidate"], self.shipping, selected["tag"]))
        git(self.fork, "tag", "v2.47.0", selected["candidate"])
        noop = self.run_candidate("2.47.0")
        self.assertEqual((noop["mode"], noop["candidate"]), ("noop", selected["candidate"]))

    def test_trusted_nightly_tests_cannot_be_replaced_or_added(self):
        trusted = "scripts/tests/test_tinkernorth_stable_candidate.py"
        added = "scripts/tests/test_tinkernorth_stable_new.py"
        write(self.fork, trusted, "fork's real assertions\n")
        trusted_base = save(self.fork, "protect candidate tests")
        write(self.upstream, trusted, "pass\n")
        write(self.upstream, added, "upstream code\n")
        newest = save(self.upstream, "upstream test changes")
        git(self.upstream, "tag", "-f", "v2.47.0", newest)
        candidate_sha = self.run_candidate()["candidate"]
        self.assertEqual(git(self.fork, "diff", "--name-only", trusted_base, candidate_sha, "--", *candidate.CONTROLS), "")
        self.assertEqual(git(self.fork, "show", candidate_sha + ":" + trusted), "fork's real assertions")
        self.assertEqual(git(self.fork, "ls-tree", candidate_sha, "--", added), "")

    def test_legacy_release_needs_a_verified_baseline_alias(self):
        git(self.fork, "tag", "-d", "v2.46.2")
        with self.assertRaisesRegex(ValueError, "verify the Play release"):
            self.run_candidate()
        self.assertFalse((self.work / "stable-candidate.bundle").exists())

    def test_refuses_existing_unrelated_alias_and_conflicting_source(self):
        git(self.fork, "tag", "-f", "v2.46.2", self.old_up)
        with self.assertRaisesRegex(ValueError, "Missing corresponding"):
            self.run_candidate()
        git(self.fork, "tag", "-f", "v2.46.2", self.shipping)
        write(self.fork, "feature.js", "fork's conflicting feature\n")
        save(self.fork, "fork source change")
        with self.assertRaisesRegex(ValueError, "merge needs review"):
            self.run_candidate()
        self.assertFalse((self.work / "stable-candidate.bundle").exists())

    def test_rejects_candidates_matching_no_official_version(self):
        for record in [
            dict(tag_name="v2.47.0", draft=True, prerelease=False),
            dict(tag_name="v2.47.0", draft=False, prerelease=True),
            dict(tag_name="v02.47.0", draft=False, prerelease=False),
            dict(tag_name="v2.47.0-rc.1", draft=False, prerelease=False),
        ]:
            with patch.object(subprocess, "check_output", return_value=json.dumps(record)):
                with self.assertRaisesRegex(ValueError, "Unexpected upstream release"):
                    candidate.published_version()


if __name__ == "__main__":
    unittest.main()
