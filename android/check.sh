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
adb install "$testdir/emulator-test.apk"
adb logcat -c
adb shell am start -W -n com.qaesholding.downloader/.MainActivity
for _ in $(seq 1 65); do
  adb logcat -d -s QAES_TEST AndroidRuntime chromium > "$testdir/device.log"
  if grep -qE 'PASSED|FAILED|FATAL EXCEPTION' "$testdir/device.log"; then break; fi
  sleep 2
done
cat "$testdir/device.log"
grep -q PASSED "$testdir/device.log"
mkdir -p "$testdir/results"
adb pull /sdcard/Movies/QaesDownloader/. "$testdir/results/"
adb pull /sdcard/Music/QaesDownloader/. "$testdir/results/"
test "$(ffprobe -v error -select_streams v:0 -show_entries stream=height -of csv=p=0 "$testdir"/results/*.mp4)" = "240"
test "$(ffprobe -v error -select_streams a:0 -show_entries stream=bit_rate -of csv=p=0 "$testdir"/results/*.mp3)" = "192000"
