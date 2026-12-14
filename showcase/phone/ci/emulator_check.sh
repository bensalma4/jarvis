#!/usr/bin/env bash
# Presses the phone app's buttons on an emulator like a person would, and keeps what happened:
# screenshots, the screen's element tree, and logcat (with any crash and its stack trace).
# Usage: emulator_check.sh <app.apk> <out-dir>
set -u
APK="$1"; OUT="$2"; PKG=com.bensalma4.jarvis.phone
mkdir -p "$OUT"
step=0

shot() { step=$((step + 1)); adb exec-out screencap -p > "$OUT/$(printf %02d $step)-$1.png"; }
# The WebView builds its accessibility tree lazily: the first dump often has no page elements yet, so try a few times.
dump() {
  for _ in 1 2 3; do
    adb shell uiautomator dump /sdcard/ui.xml >/dev/null 2>&1; adb shell cat /sdcard/ui.xml > "$OUT/ui.xml" 2>/dev/null
    grep -q 'text="[^"]' "$OUT/ui.xml" && return 0; sleep 2
  done
}
labels() { grep -o 'text="[^"]*"\|content-desc="[^"]*"' "$OUT/ui.xml" | grep -v '=""' | head -40 | tr '\n' ' '; echo; }
alive() { adb shell pidof "$PKG" >/dev/null 2>&1 && echo yes || echo no; }

# Taps the first element whose text or description matches (a regex, case-insensitive). Returns 1 if none.
tap() {
  dump
  local xy
  xy=$(python3 - "$OUT/ui.xml" "$1" <<'PY'
import re, sys, xml.etree.ElementTree as ET
try: root = ET.parse(sys.argv[1]).getroot()
except Exception: sys.exit(1)
pat = re.compile(sys.argv[2], re.I)
for n in root.iter('node'):
    label = (n.get('text') or '') + ' ' + (n.get('content-desc') or '')
    if pat.search(label.strip()):
        a, b, c, d = map(int, re.findall(r'\d+', n.get('bounds')))
        print((a + c) // 2, (b + d) // 2); break
PY
)
  [ -n "$xy" ] || { echo "no element matching: $1 (on screen: $(labels))"; return 1; }
  echo "tap '$1' at $xy"; adb shell input tap $xy; return 0
}

adb logcat -c
adb install -r "$APK" || { echo "install failed"; exit 1; }
adb shell monkey -p "$PKG" -c android.intent.category.LAUNCHER 1 >/dev/null
sleep 10; shot opened; echo "after open, running: $(alive)"
# R8 once removed ML Kit's barcode registrar from release builds; then the scan crashes the app (ci/proguard-mlkit.pro).
if adb logcat -d | grep -q "NoSuchMethodException: com.google.mlkit"; then
  echo "ML KIT STRIPPED: $(adb logcat -d | grep -m1 'NoSuchMethodException: com.google.mlkit')"; stripped=1
else echo "ML Kit registrars intact"; stripped=0; fi

tap '^Settings$' && sleep 3; shot settings
if tap 'Scan the pairing code'; then
  sleep 6; shot after-scan; echo "after scan tap, running: $(alive)"
  # The camera permission question, if it came up: allow it the way Ben would.
  if tap 'While using the app|Only this time|^Allow$'; then sleep 8; shot after-allow; echo "after allow, running: $(alive)"; fi
fi
dump; cp "$OUT/ui.xml" "$OUT/ui-final.xml" 2>/dev/null

adb logcat -d > "$OUT/logcat.txt"
echo "----- crashes"
grep -n -A40 "FATAL EXCEPTION" "$OUT/logcat.txt" | head -120 || true
echo "----- app lines"
grep -iE "tauri|barcode|$PKG|RustStdout|chromium" "$OUT/logcat.txt" | grep -iE "error|exception|crash|panic|denied|warn" | head -60 || true
exit $stripped
