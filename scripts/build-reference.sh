#!/usr/bin/env bash
# Experimental LG Volt baseline only. Never flash this output on VS876.
set -eo pipefail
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
df -h .
python3 tools/repo manifest -r -o "$ROOT/work-reference-manifest.xml"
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

source build/envsetup.sh
export USE_CCACHE=0
export ANDROID_JACK_VM_ARGS="-Dfile.encoding=UTF-8 -XX:+TieredCompilation -Xmx4G"
lunch lineage_x5-userdebug
make -j"${BUILD_JOBS:-4}" bacon
echo "LG Volt reference build only. DO NOT FLASH ON VS876."
