"""Prepare a tested merge target for the fork's nightly stable release workflow."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


UPSTREAM = "https://github.com/mattermost/mattermost-mobile.git"
SHIPPING = "tinkernorth-android"
NAMESPACE = "refs/tinkernorth-nightly"
TESTED_REF = "refs/heads/nightly-tested"
VERSION = r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}"
RELEASE_TAG = re.compile(rf"android-(check-)?v({VERSION})-([1-9][0-9]*)")
MAX_CODE = 2_100_000_000
CONTROLS = [".github/workflows", ".github/actions", ":(glob)scripts/tinkernorth-*",
            "scripts/tests"]


def git(*args, env=None):
    return subprocess.check_output(["git", *args], text=True, env=env).strip()


def commit(ref):
    return git("rev-parse", "--verify", ref + "^{commit}")


def require_ancestor(ancestor, descendant):
    if subprocess.run(["git", "merge-base", "--is-ancestor", ancestor, descendant]).returncode:
        raise ValueError(f"{ancestor} is not an ancestor of {descendant}; inspect release history")


def published_version():
    data = json.loads(subprocess.check_output(
        ["gh", "api", "repos/mattermost/mattermost-mobile/releases/latest"], text=True,
    ))
    tag = data["tag_name"]
    if data["draft"] is not False or data["prerelease"] is not False or not re.fullmatch("v" + VERSION, tag):
        raise ValueError(f"Unexpected upstream release: {tag!r}")
    return tag[1:]


def package_version(ref):
    return json.loads(git("show", f"{ref}:package.json"))["version"]


def android_code(ref, expected_version):
    if package_version(ref) != expected_version:
        raise ValueError(f"package.json at {ref} does not match {expected_version}")
    gradle = git("show", f"{ref}:android/app/build.gradle")
    names = re.findall(r'^\s*versionName\s+"([^"]+)"\s*$', gradle, re.MULTILINE)
    codes = re.findall(r"^\s*versionCode\s+([1-9][0-9]*)\s*$", gradle, re.MULTILINE)
    if names != [expected_version] or len(codes) != 1 or int(codes[0]) > MAX_CODE:
        raise ValueError(f"Expected a single Android versionName {expected_version} and valid versionCode at {ref}")
    return int(codes[0])


def release_tags():
    prefix = f"{NAMESPACE}/origin-tags/"
    names = git("for-each-ref", "--format=%(refname)", prefix).splitlines()
    return {name.removeprefix(prefix): name for name in names}


def recorded_release(mode, version, upstream_sha, base, tags):
    """Resume an unacknowledged release or verify the immutable Play release alias."""
    alias = tags.get(f"v{version}")
    builds = []
    for name, ref in tags.items():
        match = RELEASE_TAG.fullmatch(name)
        if match and not match[1] and match[2] == version:
            builds.append((int(match[3]), name, ref))
    if alias:
        alias_sha = commit(alias)
        builds = [build for build in builds if commit(build[2]) == alias_sha]
    if not builds:
        raise ValueError(f"Missing corresponding android-v{version}-CODE release tag. Check Play and reconcile the tags.")
    if mode == "resume":
        # Private same-version rebuilds can coexist with the nightly tag. Only
        # the original green, two-parent promotion is eligible for resumption.
        builds = [b for b in builds if git("show", "-s", "--format=%P", commit(b[2])).split()[1:] == [upstream_sha]]
        if len(builds) != 1:
            raise ValueError(f"No unambiguous nightly merge tag for v{version}; verify the Play release before seeding its alias")
    code, tag, ref = max(builds)
    candidate = commit(ref)
    require_ancestor(upstream_sha, candidate)
    require_ancestor(candidate, base)
    android_code(candidate, version)
    parent = commit(candidate + "^1") if mode == "resume" else base
    return dict(mode=mode, version=version, upstream_sha=upstream_sha, base=parent,
                candidate=candidate, code=code, tag=tag)


def prepare_merge(base, previous, upstream_sha, version, directory):
    # The release trains contain independent backports. Merge the *fork delta*
    # since its last official source, preserving the real upstream ancestry.
    # Always keep the shipping branch's actions, workflows and release scripts.
    with tempfile.TemporaryDirectory(dir=directory) as temp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(temp) / "index"))
        git("read-tree", upstream_sha, env=env)
        paths = subprocess.check_output(["git", "diff", "--name-only", "-z", "--no-renames",
                                         upstream_sha, base, "--", *CONTROLS])
        # Historical releases can lack whole classes of control files. Restore
        # only real changes, including additions absent from the trusted tree.
        if paths:
            subprocess.run(["git", "--literal-pathspecs", "restore", "--staged", f"--source={base}",
                            "--pathspec-from-file=-", "--pathspec-file-nul"], input=paths, env=env, check=True)
        incoming_tree = git("write-tree", env=env)
    incoming = git("commit-tree", incoming_tree, "-p", upstream_sha, "-m", "Preserve fork automation for merge")
    result = subprocess.run(["git", "merge-tree", "--write-tree", "--name-only", "--no-messages",
                             f"--merge-base={previous}", base, incoming], text=True, stdout=subprocess.PIPE)
    if result.returncode:
        print(result.stdout, file=sys.stderr)
        raise ValueError("Upstream merge needs review; no candidate was released")
    tree = result.stdout.strip()
    git("diff", "--exit-code", "--quiet", base, tree, "--", *CONTROLS)
    candidate = git("commit-tree", tree, "-p", base, "-p", upstream_sha, "-m",
                    f"Merge Mattermost Mobile v{version} into {SHIPPING}")
    android_code(candidate, version)
    git("update-ref", TESTED_REF, candidate)
    git("bundle", "create", str(directory / "stable-candidate.bundle"), TESTED_REF, "^" + base)
    return candidate


def prepare(latest, directory, upstream_url=UPSTREAM):
    base = commit("HEAD")
    current = package_version(base)
    if not re.fullmatch(VERSION, current) or not re.fullmatch(VERSION, latest):
        raise ValueError("Expected canonical MAJOR.MINOR.PATCH versions")
    git("fetch", "--no-tags", "--prune", "origin",
        f"+refs/heads/{SHIPPING}:{NAMESPACE}/shipping",
        f"+refs/tags/android-*:{NAMESPACE}/origin-tags/android-*",
        f"+refs/tags/v*:{NAMESPACE}/origin-tags/v*")
    if base != commit(f"{NAMESPACE}/shipping"):
        raise ValueError("Shipping branch changed since checkout; retry from its new tip")
    versions = sorted({current, latest})
    git("fetch", "--no-tags", upstream_url, *[
        f"+refs/tags/v{v}:{NAMESPACE}/upstream/v{v}" for v in versions])
    previous = commit(f"{NAMESPACE}/upstream/v{current}")
    require_ancestor(previous, base)
    tags = release_tags()
    # A push can succeed before Play does. Finish that release first, even
    # when a newer upstream tag appears while its publisher is being retried.
    if f"v{current}" not in tags:
        return recorded_release("resume", current, previous, base, tags)
    delivered = recorded_release("noop", current, previous, base, tags)
    if latest == current:
        return delivered
    if tuple(map(int, latest.split("."))) < tuple(map(int, current.split("."))):
        raise ValueError("Upstream latest release is older than the shipping version")
    if f"v{latest}" in tags or any(re.fullmatch(rf"android-v{re.escape(latest)}-[1-9][0-9]*", name) for name in tags):
        raise ValueError(f"Release tags for future version {latest} already exist; inspect Play before retrying")
    upstream_sha = commit(f"{NAMESPACE}/upstream/v{latest}")
    floor = android_code(upstream_sha, latest) - 1
    code = max([floor] + [int(m[3]) for tag in tags if (m := RELEASE_TAG.fullmatch(tag))]) + 1
    if code > MAX_CODE:
        raise ValueError("No remaining Android version code")
    candidate = prepare_merge(base, previous, upstream_sha, latest, directory)
    return dict(mode="release", version=latest, upstream_sha=upstream_sha, base=base,
                candidate=candidate, code=code, tag=f"android-v{latest}-{code}")


def main():
    result = prepare(published_version(), Path(os.environ["RUNNER_TEMP"]))
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        for key, value in result.items():
            print(f"{key}={value}", file=output)
    print(f"{result['mode']}: {result['tag']} at {result['candidate']}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Stable release preparation failed: {exc}")
