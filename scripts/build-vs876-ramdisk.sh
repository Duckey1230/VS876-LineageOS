#!/usr/bin/env bash
# Experimental VS876 Android ramdisk only. Never flash.
set -eo pipefail
# Docker numeric UID does not automatically populate login environment variables.
export USER="$(id -un)"
export LOGNAME="$USER"
printf 'Build identity: %s (UID %s)\n' "$USER" "$(id -u)"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="${ANDROID_WORKSPACE:-$ROOT/work/android}"
mkdir -p "$WORK"
free_kib="$(df -Pk "$WORK" | awk 'NR==2 {print $4}')"
min_free_gib="${MIN_FREE_GIB:-200}"
if (( free_kib < min_free_gib * 1024 * 1024 )); then
  echo "Need ${min_free_gib} GiB free for this build attempt; found $((free_kib / 1024 / 1024)) GiB." >&2
  exit 2
fi
for cmd in git curl python3 python java javac make; do
  command -v "$cmd" >/dev/null || { echo "Missing: $cmd" >&2; exit 2; }
done
java -version 2>&1 | grep -q 'version "1\.8\.' || { echo "Java 8 required" >&2; exit 2; }
python -c 'import sys; assert sys.version_info[0] == 2' || { echo "Python 2 required as python" >&2; exit 2; }
mkdir -p "$WORK/tools"
curl -fsSL https://storage.googleapis.com/git-repo-downloads/repo -o "$WORK/tools/repo"
cd "$WORK"
git config --global user.name "Reference Android build"
git config --global user.email "build@localhost"
python3 tools/repo init -u https://github.com/LineageOS/android.git -b cm-14.1 --no-clone-bundle --depth=1
mkdir -p .repo/local_manifests
cp "$ROOT/manifests/lg_volt.xml" .repo/local_manifests/lg_volt.xml
python3 tools/repo sync -c -j4 --no-tags --no-clone-bundle --optimized-fetch --fail-fast
# The ARM WebView repository stores its APK in Git LFS. Hydrate and verify it before compiling.
webview_dir=external/chromium-webview/prebuilt/arm
webview_apk="$webview_dir/webview.apk"
if head -c 43 "$webview_apk" | grep -q '^version https://git-lfs.github.com/spec/v1'; then
    expected_sha="$(sed -n 's/^oid sha256://p' "$webview_apk")"
    expected_size="$(sed -n 's/^size //p' "$webview_apk")"
    echo "Downloading ARM WebView Git LFS object ($expected_size bytes)"
    git -C "$webview_dir" lfs install --local
    git -C "$webview_dir" lfs pull --include="webview.apk" --exclude=""
    printf '%s  %s\n' "$expected_sha" "$webview_apk" | sha256sum -c -
    test "$(stat -c %s "$webview_apk")" = "$expected_size"
fi
unzip -tq "$webview_apk"
echo "ARM WebView APK integrity check passed."
df -h .
python3 tools/repo manifest -r -o "$ROOT/work-vs876-ramdisk-manifest.xml"
# Remove the obsolete Volt resource override only when the base no longer defines it.
python3 - <<'PY'
from pathlib import Path
import re
overlay = Path("device/lge/x5/overlay/frameworks/base/core/res/res/values/config.xml")
base = Path("frameworks/base/core/res/res/values")
name = "config_wifi_ipreachability_monitor"
if not any(re.search(r'name\s*=\s*["\x27]' + name + r'["\x27]', p.read_text()) for p in base.glob("*.xml")):
    original = overlay.read_text()
    updated, count = re.subn(r'(?m)^[ \t]*<bool name="config_wifi_ipreachability_monitor">false</bool>[ \t]*\n?', "", original)
    if count:
        overlay.write_text(updated)
        print("Removed obsolete Volt Wi-Fi resource override")
    elif name in original:
        raise SystemExit("Unexpected obsolete Wi-Fi resource syntax; inspect overlay")
PY

python3 "$ROOT/scripts/prepare-vs876-ramdisk.py" "$WORK" "$ROOT/work/ramdisk-report"
source build/envsetup.sh
export USE_CCACHE=0
lunch lineage_x5-userdebug
# Build only the startup environment, not the full ROM or boot image.
# Android 7 core/main.mk declares ramdisk as a phony target depending on the
# actual absolute INSTALLED_RAMDISK_TARGET. Let the build system resolve it.
make -j"${BUILD_JOBS:-4}" ramdisk
test -s out/target/product/x5/ramdisk.img
python3 - "$ROOT" "$WORK" <<'PY'
import importlib.util, json, sys
from pathlib import Path
root, workspace = map(Path, sys.argv[1:])
spec = importlib.util.spec_from_file_location("layout", root / "scripts/package-vs876-layout.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
ramdisk = workspace / "out/target/product/x5/ramdisk.img"
records = module.cpio_inventory(ramdisk.read_bytes())
paths = {x["path"].lstrip("./") for x in records}
required = {"init", "init.rc", "fstab.qcom", "init.qcom.rc", "ueventd.qcom.rc", "sepolicy"}
missing = required - paths
report = {"status": "source-built ramdisk; NOT FLASHABLE", "sha256": module.sha(ramdisk.read_bytes()),
          "bytes": ramdisk.stat().st_size, "missing_startup_files": sorted(missing),
          "inventory": records}
(root / "work/ramdisk-report/ramdisk-inventory.json").write_text(json.dumps(report, indent=2) + "\n")
if missing:
    raise SystemExit(f"Missing startup files: {missing}")
print("Ramdisk inventory:", len(records), "entries; required startup files present")
PY
