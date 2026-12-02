#!/usr/bin/env bash
# Verify the public fixture on the disposable Linux runner used by candidate checks.
set -euo pipefail

[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_OS:-}" == Linux ]]
bundle=${1:?Expected Android App Bundle}
fixture_id=${ANDROID_APPLICATION_ID:?}
fixture_code=${TINKERNORTH_ANDROID_VERSION_CODE:?}

work="$RUNNER_TEMP/android-smoke"
mkdir -p "$work"
jar="$work/bundletool.jar"
curl --fail --silent --show-error --location --retry 3 --output "$jar" \
    https://github.com/google/bundletool/releases/download/1.18.3/bundletool-all-1.18.3.jar
echo "a099cfa1543f55593bc2ed16a70a7c67fe54b1747bb7301f37fdfd6d91028e29  $jar" | sha256sum --check
manifest=(java -jar "$jar" dump manifest "--bundle=$bundle")
[[ "$("${manifest[@]}" --xpath='/manifest/@package')" == "$fixture_id" ]]
[[ "$("${manifest[@]}" --xpath='/manifest/@android:versionName')" == "$(jq -er .version package.json)" ]]
[[ "$("${manifest[@]}" --xpath='/manifest/@android:versionCode')" == "$fixture_code" ]]
unzip -p "$bundle" BUNDLE-METADATA/com.android.tools.build.obfuscation/proguard.map > "$work/proguard.map"
[[ -s "$work/proguard.map" ]]
unzip -Z1 "$bundle" > "$work/entries"
for abi in armeabi-v7a arm64-v8a x86 x86_64; do
    grep -q "^base/lib/$abi/" "$work/entries"
done

# The disposable fixture uses its own key solely to install APKs on this emulator.
keytool -genkeypair -noprompt -keystore "$work/fixture.jks" -storetype JKS -storepass android \
    -keypass android -alias fixture -keyalg RSA -keysize 2048 -validity 2 -dname 'CN=CI Fixture'
java -jar "$jar" build-apks "--bundle=$bundle" "--output=$work/fixture.apks" --mode=universal \
    "--ks=$work/fixture.jks" --ks-key-alias=fixture --ks-pass=pass:android --key-pass=pass:android
unzip -p "$work/fixture.apks" universal.apk > "$work/fixture.apk"

image='system-images;android-35;google_apis;x86_64'
"$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager" "$image"
export ANDROID_AVD_HOME="$work/avd"
mkdir -p "$ANDROID_AVD_HOME"
echo no | "$ANDROID_HOME/cmdline-tools/latest/bin/avdmanager" create avd --name fixture --package "$image" --device pixel_4_xl
sudo chmod a+rw /dev/kvm
"$ANDROID_HOME/emulator/emulator" -avd fixture -port 5554 -accel on -no-window -no-audio \
    -no-boot-anim -no-snapshot -gpu swiftshader_indirect -memory 2048 > "$work/emulator.log" 2>&1 &
emulator_pid=$!
adb=("$ANDROID_HOME/platform-tools/adb" -s emulator-5554)
# shellcheck disable=SC2329 # Invoked by the EXIT trap.
cleanup() {
    if (( $? != 0 )); then
        tail -80 "$work/emulator.log"
        timeout 10 "${adb[@]}" logcat -d -t 200 AndroidRuntime:E ReactNativeJS:E '*:S' || true
    fi
    kill "$emulator_pid" 2>/dev/null || true
}
trap cleanup EXIT
timeout 180 "${adb[@]}" wait-for-device
deadline=$((SECONDS + 300))
until [[ "$("${adb[@]}" shell getprop sys.boot_completed | tr -d '\r')" == 1 ]]; do
    kill -0 "$emulator_pid"
    (( SECONDS < deadline )) || { echo 'Timed out waiting for Android to boot.' >&2; exit 1; }
    sleep 3
done
"${adb[@]}" shell wm dismiss-keyguard
"${adb[@]}" shell settings put secure autofill_service null
# The first screen is local. Keep the public fixture offline, including Firebase registration.
"${adb[@]}" shell cmd connectivity airplane-mode enable
"${adb[@]}" shell svc wifi disable
"${adb[@]}" install -g "$work/fixture.apk"
launcher=$("${adb[@]}" shell cmd package resolve-activity --brief -a android.intent.action.MAIN \
    -c android.intent.category.LAUNCHER -p "$fixture_id" | tr -d '\r' | tail -1)
[[ "$launcher" == "$fixture_id/"* ]]
"${adb[@]}" shell am start -W -S -n "$launcher"

# A foreground process alone misses failures while Hermes renders the first screen.
# The server header is also visible in production when the accessibility tree groups the inputs.
deadline=$((SECONDS + 120))
while (( SECONDS < deadline )); do
    if timeout 10 "${adb[@]}" shell uiautomator dump /sdcard/fixture-window.xml >/dev/null 2>&1 &&
        "${adb[@]}" exec-out cat /sdcard/fixture-window.xml > "$work/window.xml" &&
        grep -Fq "package=\"$fixture_id\"" "$work/window.xml" &&
        grep -Eq 'resource-id="([^"]*:id/)?(server_form\.server_url\.input|server_header\.title\.connect_to_server|onboarding\.screen)"|text="Connect to your server"' "$work/window.xml"; then
        echo 'The optimized app rendered its first screen.'
        exit 0
    fi
    sleep 3
done
echo 'Timed out waiting for the installed app to render its first screen.' >&2
exit 1
