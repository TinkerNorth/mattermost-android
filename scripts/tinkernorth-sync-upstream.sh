#!/usr/bin/env bash
# Create a review branch and PR for a published Mattermost Mobile release.
set -euo pipefail

upstream=mattermost/mattermost-mobile
fork=TinkerNorth/mattermost-android
base=tinkernorth-android

if (( $# > 1 )); then
    echo 'Usage: tinkernorth-sync-upstream.sh [vMAJOR.MINOR.PATCH]' >&2
    exit 2
fi

# gh selects GitHub's designated latest release when no tag was supplied.
tag=$(gh release view --repo "$upstream" --json tagName,isDraft,isPrerelease \
    --jq 'select((.isDraft or .isPrerelease) == false) | .tagName' -- "$@")
if [[ ! $tag =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    echo 'Choose a published, stable Mattermost Mobile release such as v2.46.2.' >&2
    exit 1
fi
commit=$(gh api "repos/$upstream/commits/$tag" --jq '.sha')
branch="upstream/$tag"
ahead=$(gh api "repos/$fork/compare/$base...mattermost:$commit?per_page=1" --jq '.ahead_by')
if [[ $ahead == 0 ]]; then
    echo "$base already includes Mattermost Mobile $tag ($commit)."
    exit 0
fi

# Leave existing reviews, conflict resolutions, and deliberately closed PRs alone.
pr=$(gh api "repos/$fork/pulls?state=all&base=$base&head=TinkerNorth:$branch&per_page=1" \
    --jq '.[] | "\(.state) \(.html_url)"')
if [[ -n $pr ]]; then
    echo "Existing pull request for $tag: $pr"
    exit 0
fi

# A retry may find the branch already created by an earlier run.
existing=$(gh api "repos/$fork/git/matching-refs/heads/$branch" \
    --jq ".[] | select(.ref == \"refs/heads/$branch\") | .object.sha")
if [[ -z $existing ]]; then
    if ! gh api --method POST "repos/$fork/git/refs" \
        -f "ref=refs/heads/$branch" -f "sha=$commit" --silent; then
        echo "If Actions lacks permission for upstream workflow changes, run scripts/tinkernorth-sync-upstream.sh $tag locally as a maintainer." >&2
        exit 1
    fi
elif [[ $existing != "$commit" ]]; then
    echo "Existing branch $branch points to $existing. Inspect it before opening a PR for $commit." >&2
    exit 1
fi

gh pr create --repo "$fork" --base "$base" --head "$branch" \
    --title "Merge Mattermost Mobile $tag" \
    --body "[Upstream release $tag](https://github.com/$upstream/releases/tag/$tag), pinned to $commit. Check server compatibility and review the Android customizations. Use **Create a merge commit** to preserve upstream history."
