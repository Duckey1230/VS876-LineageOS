#!/usr/bin/env python3
"""Prepare a source-built VS876 ramdisk candidate, never a flashable ROM."""
import argparse
import difflib
import json
import re
import subprocess
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument("workspace", type=Path)
p.add_argument("report", type=Path)
a = p.parse_args()
root = a.workspace
x5 = root / "device/lge/x5"
common = root / "device/lge/msm8226-common"
pins = {x5: "ce4502f9a442756ee7defdbcd14acf7ed1a66c04",
        common: "ef16ceb459ccacc021e561c49a4abe1343965526"}
# The git tree endpoint supplies tree IDs; verify the source trees, not commit IDs.
for directory, expected in pins.items():
    actual = subprocess.check_output(["git", "-C", str(directory), "rev-parse", "HEAD^{tree}"], text=True).strip()
    if actual != expected:
        raise SystemExit(f"Unexpected source tree {directory}: {actual}; expected {expected}")

changes = []
def edit(path, transform):
    old = path.read_text()
    new = transform(old)
    if new == old:
        raise ValueError(f"No change made in {path}")
    path.write_text(new)
    rel = str(path.relative_to(root))
    changes.extend(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                        fromfile="a/" + rel, tofile="b/" + rel))

def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Expected exactly one occurrence of {old!r}")
    return text.replace(old, new)

def init(text):
    text = replace(text, '    property_set("ro.product.model", "LG-LS740");',
                   '    property_set("ro.product.model", "LG-VS876");')
    # Keep build-generated fingerprint/description instead of impersonating Sprint stock.
    for name in ("ro.build.description", "ro.build.fingerprint", "telephony.lteOnCdmaDevice",
                 "ro.telephony.ril_class"):
        pattern = r'(?m)^    property_set\("' + re.escape(name) + r'", "[^"]*"\);\n'
        text, count = re.subn(pattern, "", text)
        if count != 1:
            raise ValueError(f"Unexpected vendor init property: {name}")
    return text
edit(x5 / "init/init_x5.cpp", init)

def properties(text):
    # Remove Sprint defaults; do not substitute unverified carrier provisioning.
    for name in ("ro.cdma.home.operator.numeric", "ro.cdma.home.operator.alpha",
                 "ro.telephony.default_network", "ro.ril.def.preferred.network"):
        text, count = re.subn(r"(?m)^" + re.escape(name) + r"=.*\n", "", text)
        if count != 1:
            raise ValueError(f"Unexpected property: {name}")
    return text
edit(x5 / "system.prop", properties)

def board(text):
    for old, new in [
        ("TARGET_REQUIRES_BUMP := true", "TARGET_REQUIRES_BUMP := false"),
        ("--ramdisk_offset 0x02000000", "--ramdisk_offset 0x01000000"),
        ("BOARD_NFC_CHIPSET := pn544", "BOARD_NFC_CHIPSET := pn547"),
        ('BOARD_NFC_DEVICE := "/dev/pn544"', 'BOARD_NFC_DEVICE := "/dev/pn547"'),
        ("BOARD_CACHEIMAGE_PARTITION_SIZE    := 884000000",
         "BOARD_CACHEIMAGE_PARTITION_SIZE    := 943718400"),
    ]:
        text = replace(text, old, new)
    return text
edit(x5 / "BoardConfig.mk", board)
edit(x5 / "lineage.mk", lambda s: replace(replace(s, "PRODUCT_RELEASE_NAME := LG Volt",
                                                   "PRODUCT_RELEASE_NAME := LG Lucid 3"),
                                           "PRODUCT_MODEL := x5", "PRODUCT_MODEL := LG-VS876"))
edit(x5 / "rootdir/ueventd.qcom.rc", lambda s: replace(s, "/dev/pn544 ", "/dev/pn547 "))

# Compare existing mount source names with verified stock mapping. Do not invent
# a filesystem type or flags for /eri; unverified entries are explicit blockers.
profile = json.loads((Path(__file__).resolve().parents[1] / "device/vs876-kernel-profile.json").read_text())
expected = {"/" + name: block for name, block in profile["partition_mounts"].items()}
fstab = common / "rootdir/fstab.qcom"
mounts = {}
for line in fstab.read_text().splitlines():
    if not line.strip() or line.lstrip().startswith("#"):
        continue
    fields = line.split()
    if len(fields) >= 5 and "/by-name/" in fields[0]:
        mounts.setdefault(fields[1], []).append(dict(partition=fields[0].split("/")[-1],
                                                     fs=fields[2], flags=fields[3], fs_mgr=fields[4]))
mismatches = {mount: {"expected": part, "actual": mounts.get(mount, [])}
              for mount, part in expected.items()
              if not mounts.get(mount) or any(x["partition"] != part for x in mounts[mount])}
a.report.mkdir(parents=True, exist_ok=True)
(a.report / "device-source.patch").write_text("".join(changes))
(a.report / "source-adaptation.json").write_text(json.dumps({
    "status": "experimental source adaptation; not flashable",
    "expected_partition_mapping": expected, "reference_mounts": mounts,
    "unresolved_mounts": mismatches,
    "unverified_reference_mounts": sorted(set(mounts) - set(expected)),
    "unverified": ["stock /eri filesystem and init mount flags", "stock /mpt presence",
                   "stock encryption and fstab flags", "Verizon radio and vendor HALs",
                   "NFC userspace and SELinux", "bootloader authentication",
                   "actual hardware boot"],
}, indent=2) + "\n")
print("Verizon source adaptation prepared; remaining mounts:", mismatches)
