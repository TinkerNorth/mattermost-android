"""Promote a tested, official Mattermost version to TinkerNorth's Play internal track."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time


FORK = "TinkerNorth/mattermost-android"
UPSTREAM = "mattermost/mattermost-mobile"
FORK_URL = f"https://github.com/{FORK}.git"
UPSTREAM_URL = f"https://github.com/{UPSTREAM}.git"
PUSH_URL = f"git@github.com:{FORK}.git"
BRANCH = "refs/heads/tinkernorth-android"
WORKFLOW = ".github/workflows/tinkernorth-android.yml"
PLAY_JOB = "Sign and verify or release to internal testing"
PLAY_STEP = "Verify Play access or publish the tagged internal build"
ZERO = "0" * 40


class PromotionError(Exception):
    """An invariant of the automatic release was not satisfied."""


def require(condition, message):
    if not condition:
        raise PromotionError(message)


def command(*args):
    return subprocess.check_output(args, text=True).strip()


def api(path):
    return json.loads(command("gh", "api", path))


def git(*args):
    return command("git", *args)


def remote_tag(tag):
    ref = f"refs/tags/{tag}"
    output = git("ls-remote", FORK_URL, ref, ref + "^{}")
    refs = {name: oid for oid, name in (line.split() for line in output.splitlines())}
    return refs.get(ref + "^{}", refs.get(ref))


def validate_inputs(env):
    mode, version, code = (env[k] for k in ("MODE", "VERSION", "CODE"))
    require(mode in ("release", "resume"), "Unknown promotion mode.")
    require(re.fullmatch(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", version),
            "Expected an official stable semantic version.")
    require(re.fullmatch(r"[1-9][0-9]{0,9}", code) and int(code) <= 2100000000,
            "Invalid Google Play version code.")
    require(env["RELEASE_TAG"] == f"android-v{version}-{code}", "Release tag does not match the version and code.")
    require(all(re.fullmatch(r"[0-9a-f]{40}", env[key]) for key in ("BASE", "CANDIDATE", "UPSTREAM_SHA")),
            "Expected full lowercase Git commit IDs.")
    require(env["GITHUB_REPOSITORY"] == FORK and re.fullmatch(r"[1-9][0-9]*", env["GITHUB_REPOSITORY_ID"]),
            "Run this workflow in the configured fork.")
    return mode, version


def verify_candidate(env, mode, version):
    base, candidate, upstream_sha = (env[key] for key in ("BASE", "CANDIDATE", "UPSTREAM_SHA"))
    upstream_tag = f"v{version}"
    release = api(f"repos/{UPSTREAM}/releases/tags/{upstream_tag}")
    require(release["tag_name"] == upstream_tag and not release["draft"] and not release["prerelease"],
            "Upstream no longer lists this tag as a published stable release.")
    git("fetch", "--no-tags", UPSTREAM_URL, f"+refs/tags/{upstream_tag}:refs/nightly/official-release")
    require(git("rev-parse", "refs/nightly/official-release^{commit}") == upstream_sha,
            "The upstream tag changed after the checks.")
    git("fetch", "--no-tags", FORK_URL, f"+{BRANCH}:refs/nightly/live-shipping")
    live_head = git("rev-parse", "refs/nightly/live-shipping")
    if mode == "release":
        require(live_head == base, "The shipping branch moved. Test a new candidate.")
        current = json.loads(git("show", base + ":package.json"))["version"]
        require(tuple(map(int, version.split("."))) > tuple(map(int, current.split("."))),
                "The candidate must advance the shipping version.")
        require(remote_tag(env["RELEASE_TAG"]) is None and remote_tag(upstream_tag) is None,
                "A release tag or version alias already exists. Reconcile the existing release.")
        bundle = str(Path(env["RUNNER_TEMP"]) / "stable-candidate.bundle")
        git("bundle", "verify", bundle)
        require(any(line.split()[0] == candidate for line in git("bundle", "list-heads", bundle).splitlines()),
                "The test bundle does not advertise the planned candidate.")
        git("fetch", "--no-tags", bundle, candidate)
    else:
        require(remote_tag(env["RELEASE_TAG"]) == candidate, "The release tag is missing or has changed.")
        git("merge-base", "--is-ancestor", candidate, live_head)
    require(git("show", "-s", "--format=%P", candidate).split() == [base, upstream_sha],
            "The candidate does not have the tested shipping and upstream parents.")
    require(json.loads(git("show", candidate + ":package.json"))["version"] == version,
            "The candidate's package version differs from the upstream release.")
    git("diff", "--quiet", base, candidate, "--", ".github/workflows", ".github/actions",
        ":(glob)scripts/tinkernorth-*", "scripts/tests")


def push_candidate(env):
    refs = git("ls-remote", "--refs", FORK_URL, "refs/tags/android-*").splitlines()
    pattern = r"refs/tags/android-(?:check-)?v[0-9]+\.[0-9]+\.[0-9]+-([1-9][0-9]*)"
    for ref in refs:
        match = re.fullmatch(pattern, ref.split()[1])
        require(not match or int(match[1]) < int(env["CODE"]),
                "Another release or check used the proposed version code. Test a new candidate.")
    # A normal fast-forward push rejects intervening new commits. Also require the
    # precise advertised old state in case the remote branch was rewound. Git's
    # receive transaction checks that these OIDs are still current when it writes.
    hook = """#!/bin/sh
set -eu
branch_ok=false
tag_ok=false
while read -r local_ref local_oid remote_ref old_oid; do
    [ "$local_oid" = "$CANDIDATE" ] || exit 1
    case "$remote_ref" in
        refs/heads/tinkernorth-android) [ "$old_oid" = "$BASE" ]; branch_ok=true ;;
        "refs/tags/$RELEASE_TAG") [ "$old_oid" = "$ZERO_OID" ]; tag_ok=true ;;
        *) exit 1 ;;
    esac
done
[ "$branch_ok" = true ] && [ "$tag_ok" = true ]
"""
    with tempfile.TemporaryDirectory() as hook_dir:
        path = Path(hook_dir) / "pre-push"
        path.write_text(hook)
        path.chmod(0o700)
        candidate = env["CANDIDATE"]
        subprocess.run(
            ["git", "-c", f"core.hooksPath={hook_dir}", "push", "--atomic", PUSH_URL,
             f"{candidate}:{BRANCH}", f"{candidate}:refs/tags/{env['RELEASE_TAG']}"],
            env=dict(env, ZERO_OID=ZERO), check=True,
        )


def release_run(env):
    candidate, tag = env["CANDIDATE"], env["RELEASE_TAG"]
    repo_id = int(env["GITHUB_REPOSITORY_ID"])
    route = (f"repos/{FORK}/actions/workflows/{WORKFLOW.rsplit('/', 1)[1]}/runs"
             f"?head_sha={candidate}&branch={tag}&event=push&per_page=100")
    runs = api(route)["workflow_runs"]
    for run in runs:
        if (run["head_sha"] == candidate and run["head_branch"] == tag and run["event"] == "push"
                and run["path"] == WORKFLOW and run["repository"]["id"] == repo_id
                and (run.get("head_repository") or {}).get("id") == repo_id):
            return run
    return None


def completed_upload(run_id):
    jobs = api(f"repos/{FORK}/actions/runs/{run_id}/jobs?filter=latest&per_page=100")["jobs"]
    return any(job["name"] == PLAY_JOB and job["conclusion"] == "success"
               and any(step["name"] == PLAY_STEP and step["conclusion"] == "success"
                       for step in job.get("steps", [])) for job in jobs)


def wait_for_play(env, mode):
    start = time.monotonic()
    rerun_requested = False
    last_status = None
    while time.monotonic() - start < 120 * 60:
        run = release_run(env)
        if not run:
            require(time.monotonic() - start < 5 * 60, "No matching tag-triggered Android release run appeared.")
        else:
            status = (run["html_url"], run["run_attempt"], run["status"], run["conclusion"])
            if status != last_status:
                print(f"{run['html_url']} attempt {run['run_attempt']}: {run['conclusion'] or run['status']}", flush=True)
                last_status = status
            if run["status"] == "completed":
                if run["conclusion"] == "success":
                    require(completed_upload(run["id"]), "The run did not complete the Play upload step.")
                    return
                if mode != "resume" or run["conclusion"] not in ("failure", "timed_out") or run["run_attempt"] != 1:
                    raise PromotionError("Play release was not successful. The upstream-version alias was not created.")
                if not rerun_requested:
                    command("gh", "run", "rerun", str(run["id"]), "--failed", "--repo", FORK)
                    rerun_requested = True
        time.sleep(30)
    raise PromotionError("Timed out waiting for Play. A later run can resume confirmation.")


def confirm_version(env, version):
    tag, candidate = "v" + version, env["CANDIDATE"]
    require(remote_tag(env["RELEASE_TAG"]) == candidate, "The release tag changed before confirmation.")
    git("fetch", "--no-tags", FORK_URL, f"+{BRANCH}:refs/nightly/live-shipping")
    git("merge-base", "--is-ancestor", candidate, "refs/nightly/live-shipping")
    existing = remote_tag(tag)
    if existing is None:
        # No force: a concurrent creator of a different alias must win or fail,
        # never be replaced. Re-read so same-SHA concurrent confirmations succeed.
        result = subprocess.run(["git", "push", PUSH_URL, f"{candidate}:refs/tags/{tag}"])
        existing = remote_tag(tag)
        require(result.returncode == 0 or existing == candidate, "Could not create the confirmed version alias.")
    require(existing == candidate, f"{tag} already points to a different commit.")
    print(f"Confirmed {tag} at {candidate}: {env['RELEASE_TAG']} is on Google Play internal testing.")


def main():
    env = os.environ
    mode, version = validate_inputs(env)
    verify_candidate(env, mode, version)
    if mode == "release":
        push_candidate(env)
    wait_for_play(env, mode)
    confirm_version(env, version)


if __name__ == "__main__":
    try:
        main()
    except (KeyError, ValueError, OSError, subprocess.CalledProcessError, PromotionError) as exc:
        sys.exit(f"Promotion stopped: {exc}")
