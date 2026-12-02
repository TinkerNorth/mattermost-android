# Nightly Android releases

Every night at 07:17 UTC, **Nightly stable Android release** checks the latest published stable release of Mattermost Mobile. In Toronto that is 2:17 a.m. in winter and 3:17 a.m. in summer. The workflow exits after checking the release record when that version has already shipped. Development commits, release candidates, and prereleases do not enter the pipeline. [Nightly runs](https://github.com/TinkerNorth/mattermost-android/actions/workflows/tinkernorth-upstream.yml) · [Official mobile releases](https://github.com/mattermost/mattermost-mobile/releases)

1. The workflow combines the fork's changes with the official source, using the previous official tag as the merge base. The proposed commit has the shipping tip and the new upstream tag as its two parents. It keeps the fork's workflows, actions and release scripts. A source conflict, moved tag, inconsistent release record or mismatched Android version stops the run.
2. Read-only runners test that exact commit. The gates include lint, type checking, translations, Jest, native Android unit tests, an optimized four-ABI bundle, the R8 mapping and a cold launch on a GitHub-hosted emulator. The candidate uses a public fixture Firebase client. Only the existing signing pipeline has the private Play configuration.
3. With both checks green and the shipping tip still at the tested base, promotion advances `tinkernorth-android` and creates `android-vX.Y.Z-CODE` in a single Git push. The Android version name matches Mattermost's version. The code advances past every recorded Android release and verification tag and is at least the upstream Gradle code.
4. The tag push triggers **Android bundle**, which builds and signs the shipping app and uploads it to Google Play internal testing. Once that run confirms a successful Play upload, the fork creates `vX.Y.Z` at the exact shipped fork commit. Each repository therefore has its own commit for the same version tag. [Android bundle runs](https://github.com/TinkerNorth/mattermost-android/actions/workflows/tinkernorth-android.yml) · [Signing and Play configuration](android-internal-release.md)

## Run or recover a release

Use **Run workflow** on `tinkernorth-android` to check immediately. Select **Run the full candidate checks without merging or publishing** for a rehearsal. If there is no new upstream version, the rehearsal exercises the current shipping source.

A failure before the merge leaves the shipping branch at its previous commit and creates no new tags. If a candidate fails, inspect the failing job, fix the fork on the shipping branch and rerun. When merge conflicts require manual resolution, preserve the previous release's fork changes and review changes against the official source. For a manual release, follow the [internal release procedure](android-internal-release.md).

If Play fails after the merge, the shipping branch and Android build tag already identify the tested commit. The version tag is withheld. The next nightly resumes that exact release before taking a newer one. It retries a failed or timed-out publisher once. After repeated failures, inspect the signing or Play error and rerun the tagged publishing workflow after correcting it. Rerun the nightly to confirm delivery and record the version tag. Keep the Android code and the existing tags intact. [Play publish runs](https://github.com/TinkerNorth/mattermost-android/actions/workflows/tinkernorth-android.yml)

Version `v2.46.2` was already on Play when nightlies were introduced. Its fork tag records the successful `android-v2.46.2-843` commit. [Original Play upload](https://github.com/TinkerNorth/mattermost-android/actions/runs/46295757065)

Fetch the two tags into separate namespaces when comparing the fork with upstream. In a checkout with an `upstream` remote for `mattermost/mattermost-mobile`, run the following commands.

```sh
git fetch --no-tags upstream refs/tags/v2.46.2:refs/tinkernorth/official/v2.46.2
git fetch --no-tags origin refs/tags/v2.46.2:refs/tinkernorth/shipped/v2.46.2
git diff refs/tinkernorth/official/v2.46.2 refs/tinkernorth/shipped/v2.46.2
```

## Promotion access

The promotion job on the shipping branch receives `STABLE_RELEASE_DEPLOY_KEY` from the `stable-promotion` GitHub environment. Its repository-scoped SSH push triggers the tag publisher. Candidate test jobs run without that key, Play credentials or signing credentials.

Release tag rules allow administrators and write deploy keys to create `android-v*` and `v*` tags. Only administrators can change or delete those protected tags, or create a manual `android-check-v*` tag. GitHub grants the creation exception to every write deploy key on this fork. Review that access before adding another key. To revoke unattended promotion, remove the nightly deploy key from the repository. The schedule and the signing workflow can also be disabled individually under Actions.
