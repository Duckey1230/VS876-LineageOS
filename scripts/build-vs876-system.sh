#!/usr/bin/env bash
# Experimental VS876 system image; inherited vendor files unverified. Never flash.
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
cp "$ROOT/manifests/vs876_system.xml" .repo/local_manifests/lg_volt.xml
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
python3 tools/repo manifest -r -o "$ROOT/work-vs876-system-manifest.xml"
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

mkdir -p "$ROOT/work/system-report"
python3 "$ROOT/scripts/prepare-vs876-ramdisk.py" "$WORK" "$ROOT/work/system-report"
# Match the successfully compiled Verizon kernel rather than building the Sprint defconfig.
test "$(git -C kernel/lge/msm8226 rev-parse HEAD)" = d9741db92e2d20018731033fccb54354e093b72e
test "$(git -C vendor/lge rev-parse HEAD)" = ca1e70851ce64af4fbdd6b1a61d5d262153dff18
stock="$ROOT/work/stock-kernel"
git init "$stock"
git -C "$stock" remote add origin https://github.com/elisam98/android_kernel_lge_x5.git
git -C "$stock" fetch --depth=1 origin cda99fa90e3587c8e94ebb7c2fddf7ed102704e9
git -C "$stock" checkout --detach FETCH_HEAD
python3 "$ROOT/scripts/prepare-vs876-kernel.py" "$WORK/kernel/lge/msm8226" "$stock"
python3 - <<'PY'
from pathlib import Path
p = Path("device/lge/x5/BoardConfig.mk")
s = p.read_text()
old = "TARGET_KERNEL_CONFIG := x5_cyanogenmod_defconfig"
assert s.count(old) == 1
p.write_text(s.replace(old, "TARGET_KERNEL_CONFIG := vs876_lineage_defconfig"))
PY
source build/envsetup.sh
export USE_CCACHE=0
export ANDROID_JACK_VM_ARGS="-Dfile.encoding=UTF-8 -XX:+TieredCompilation -Xmx4G"
lunch lineage_x5-userdebug
# Fail early if the loopback Jack server cannot communicate, rather than wasting a full compile.
jack_admin=prebuilts/sdk/tools/jack-admin
jack_diagnostics() {
    echo "Jack preflight failed. Capturing local server diagnostics." >&2
    if [ -d "$HOME/.jack-server" ]; then
        find "$HOME/.jack-server" -type f -name '*.log' -print -exec tail -n 100 {} \; || true
    fi
}
if [ ! -f "$HOME/.jack-server/launcher.jar" ]; then
    "$jack_admin" install-server prebuilts/sdk/tools/jack-launcher.jar prebuilts/sdk/tools/jack-server-4.8.ALPHA.jar || { jack_diagnostics; exit 1; }
fi
export JACK_SERVER_VM_ARGUMENTS="$ANDROID_JACK_VM_ARGS"
"$jack_admin" start-server || { jack_diagnostics; exit 1; }
"$jack_admin" list server || { jack_diagnostics; exit 1; }
for version in 2.28.RELEASE 3.36.CANDIDATE 4.7.BETA; do
    "$jack_admin" update jack "prebuilts/sdk/tools/jacks/jack-$version.jar" "$version" || { jack_diagnostics; exit 1; }
done
# Test the same Jack client and compiler version used by the SDK import task.
if [ -x prebuilts/sdk/tools/jack ]; then
    JACK_VERSION=3.36.CANDIDATE prebuilts/sdk/tools/jack --version || { jack_diagnostics; exit 1; }
fi
echo "Jack preflight passed."
make -j"${BUILD_JOBS:-4}" systemimage
python3 "$ROOT/scripts/audit-vs876-system.py" --product "$WORK/out/target/product/x5" --report "$ROOT/work/system-report"
echo "Experimental VS876 system image. Vendor compatibility and bootloader acceptance NOT verified."
