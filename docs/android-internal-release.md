# Android internal releases

The Google Play internal track delivers updates to testers who have opted in and installed the app through Play. Auto-update timing depends on each tester’s Play settings. A fresh installation asks for the workspace address. Share it privately with testers.

Official stable versions use the [nightly release workflow](tinkernorth-upstream.md).

## Manually publish a reviewed commit

1. Merge the desired changes into `tinkernorth-android`. After an upstream update, check `package.json` for the new version name.
2. Pick an Android version code higher than every code previously uploaded to this Play app. The final number in the tag supplies the code. The examples below use version `2.46.2` and code `842`.
3. Optionally push a verification tag. This builds and signs the bundle, checks the R8 mapping and upload certificate, reads the internal track, and discards its Play edit.

   ```sh
   git fetch origin tinkernorth-android
   git tag android-check-v2.46.2-842 origin/tinkernorth-android
   git push origin refs/tags/android-check-v2.46.2-842
   ```

4. To deliver that same commit to testers, push the corresponding release tag. Watch **Actions → Android bundle** through the signing and Play publishing job. A successful run commits the release to internal testing.

   ```sh
   git tag android-v2.46.2-842 'android-check-v2.46.2-842^{commit}'
   git push origin refs/tags/android-v2.46.2-842
   ```

A release tag reuses the encrypted bundle from a successful matching verification tag on the exact same commit while the artifact is available.
If verification was skipped, the artifact has expired, or its digest fails validation, the release builds from source.

The same workflow can build an encrypted unsigned bundle on demand from the default branch. GitHub retains the encrypted artifact for three days. The bundle includes the matching R8 mapping for Play crash reports. The version code used by the manual workflow defaults to the upstream Gradle value.

## Configuration

| GitHub scope | Encrypted Actions secret | Purpose |
| --- | --- | --- |
| Repository | `ANDROID_ARTIFACT_PUBLIC_KEY` | ASCII-armored public key for encrypting the intermediate bundle |
| `android-build` | `ANDROID_APPLICATION_ID`, `ANDROID_FIREBASE_CLIENT_JSON` | Private Play application ID and matching Android client configuration |
| `play-internal` | `ANDROID_APPLICATION_ID`, `ANDROID_UPLOAD_CERT_SHA256` | Confirm the built package and signing certificate |
| `play-internal` | `ANDROID_UPLOAD_KEYSTORE_BASE64`, `ANDROID_UPLOAD_KEYSTORE_PASSWORD` | Sign with the existing Play upload key |
| `play-internal` | `ANDROID_ARTIFACT_PRIVATE_KEY` | Decrypt the intermediate bundle on a fresh signing runner |
| `play-internal` | `GOOGLE_WORKLOAD_IDENTITY_PROVIDER`, `GOOGLE_PLAY_SERVICE_ACCOUNT` | Exchange GitHub OIDC for short-lived Google Play API access |

The build environment accepts the default branch and the two tag patterns. The signing environment accepts only `android-v*` and `android-check-v*` tags. Repository administrators control verification tags. The nightly promotion key can create release tags. Existing tags are protected against changes by that key. Google Cloud must trust this repository’s immutable IDs, release workflow, tag push and signing environment. In Play Console, grant the service account access to this app and its testing tracks. The Android Firebase client file is separate from the server-side FCM sender credential.

For a manually shipped new upstream version, verify the successful Play upload, then create the fork’s matching `vX.Y.Z` tag at that shipped commit so the nightly recognizes it. Keep an existing version alias on its original commit when shipping a fork-only rebuild.
