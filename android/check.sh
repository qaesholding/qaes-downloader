#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
tools="$ANDROID_HOME/build-tools/35.0.0"
testdir=build/x86_64
mkdir -p "$testdir/fixture"
keytool -genkeypair -keystore "$testdir/test-only.jks" -storepass android -keypass android \
  -alias smoketest -dname CN=Emulator -validity 1 -keyalg RSA
"$tools/apksigner" sign --ks "$testdir/test-only.jks" --ks-pass pass:android \
  --out "$testdir/emulator-test.apk" "$testdir/emulator.apk"
ffmpeg -nostdin -v error -f lavfi -i color=purple:size=640x360:rate=10 -f lavfi -i anullsrc \
  -t 1 -c:v libx264 -pix_fmt yuv420p -c:a aac "$testdir/fixture/sample.mp4"
python -m http.server 9484 --bind 127.0.0.1 --directory "$testdir/fixture" &
server=$!
trap 'kill "$server" || true' EXIT
adb reverse tcp:9484 tcp:9484
# Transfer the complete APK before starting the app. Incremental APK installs
# leave runtime.zip dependent on ADB while the emulator is opening the app.
adb push "$testdir/emulator-test.apk" /data/local/tmp/qaes.apk
adb shell pm install -t /data/local/tmp/qaes.apk
adb shell logcat -c
trap 'timeout 5 adb shell logcat -d -s QAES_TEST AndroidRuntime || true; kill "$server" || true' EXIT
timeout 135 adb shell am instrument -w com.qaesholding.downloader/.Smoke | tee "$testdir/results.log"
grep -q 'qaes=PASSED' "$testdir/results.log"
mkdir -p "$testdir/results"
adb pull /sdcard/Movies/QaesDownloader/. "$testdir/results/"
adb pull /sdcard/Music/QaesDownloader/. "$testdir/results/"
test "$(ffprobe -v error -select_streams v:0 -show_entries stream=height -of csv=p=0 "$testdir"/results/*.mp4)" = "240"
test "$(ffprobe -v error -select_streams a:0 -show_entries stream=bit_rate -of csv=p=0 "$testdir"/results/*.mp3)" = "192000"
