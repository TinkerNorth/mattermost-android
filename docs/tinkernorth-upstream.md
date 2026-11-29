# Updating TinkerNorth Mattermost from upstream

The fork's default branch is `tinkernorth-android`. **Check for Mattermost updates** runs every Monday at 14:17 UTC and can also be run from the fork's Actions tab. It opens a pull request for the latest stable mobile release when the fork lacks that release commit. To select a particular stable release, enter its tag in the **Run workflow** dialog. A previously closed PR can be reopened if you decide to take that release later. [Mattermost Mobile releases](https://github.com/mattermost/mattermost-mobile/releases)

1. Open the **Merge Mattermost Mobile v…** PR in the fork. Check the upstream release notes for server compatibility.
2. Review the changes and build the Android client. Check the TinkerNorth package, server selection, Firebase client, release settings, and any changes to GitHub Actions. If the PR shows a conflict, resolve it as described below.
3. Choose **Create a merge commit**. This keeps the upstream release commit in the fork's history so the following check recognizes it and subsequent merges share a common ancestor. Creating a TinkerNorth release tag is a separate publishing step.

## Manual check and conflict resolution

From the checkout, `scripts/tinkernorth-sync-upstream.sh` runs the same check using your GitHub CLI login. Pass a tag such as `v2.46.2` to select a specific stable release. The helper leaves the current working tree and local branches in place. Use it if GitHub restricts the Actions token from creating a branch that carries upstream workflow changes.

To resolve an open update PR locally, start with a clean checkout. Substitute the PR's number below.

```sh
gh pr checkout PR_NUMBER --repo TinkerNorth/mattermost-android
git fetch origin tinkernorth-android
git merge origin/tinkernorth-android
```

Resolve the reported files, `git add` the resolutions, run `git merge --continue`, and `git push` the PR branch. Use `git merge --abort` to return to the pre-merge state if you want to start over.

The local `upstream` remote points to `https://github.com/mattermost/mattermost-mobile.git`. For a fresh clone, add it with `git remote add -t main upstream https://github.com/mattermost/mattermost-mobile.git`. `git fetch upstream` then refreshes `upstream/main` for inspecting unreleased work. The update workflow follows published releases.
