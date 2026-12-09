#!/usr/bin/env python3
"""Report on an Android system image, not a certification of hardware compatibility."""
import argparse
import hashlib
import json
import struct
from pathlib import Path

def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def image_size(path):
    with path.open("rb") as f:
        h = f.read(28)
    if h[:4] != b"\x3a\xff\x26\xed":
        return path.stat().st_size, "raw"
    magic, major, minor, header, chunk_header, block, blocks, chunks, checksum = struct.unpack("<I4H4I", h)
    if major != 1 or header < 28 or chunk_header < 12 or not block or not blocks:
        raise ValueError("Invalid sparse image header")
    return block * blocks, "Android sparse"

def inventory(root):
    result = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if not p.is_file() or p.is_symlink():
            continue
        if (rel.startswith(("vendor/", "lib/hw/", "etc/firmware/", "etc/acdbdata/")) or
                rel.endswith(".ko")):
            result[rel] = {"bytes": p.stat().st_size, "sha256": digest(p)}
    return result

def properties(path):
    return dict(line.split("=", 1) for line in path.read_text(errors="replace").splitlines()
                if "=" in line and not line.lstrip().startswith("#"))

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--product", required=True, type=Path)
    p.add_argument("--report", required=True, type=Path)
    p.add_argument("--stock-system", type=Path, help="Optional locally extracted stock system root")
    a = p.parse_args()
    a.report.mkdir(parents=True, exist_ok=True)
    system = a.product / "system"
    image = a.product / "system.img"
    props = properties(system / "build.prop")
    cap = json.loads((Path(__file__).resolve().parents[1] / "device/vs876.json").read_text())["partition_bytes"]["system"]
    expanded, kind = image_size(image)
    candidate = inventory(system)
    identity = {k: props.get(k) for k in ("ro.product.model", "ro.product.device",
                "ro.build.version.release", "ro.build.fingerprint", "ro.cdma.home.operator.alpha",
                "ro.cdma.home.operator.numeric")}
    checks = {
        "android_7_1_2": identity["ro.build.version.release"] == "7.1.2",
        "vs876_model": identity["ro.product.model"] == "LG-VS876",
        "no_sprint_default_operator": identity["ro.cdma.home.operator.alpha"] != "Sprint"
            and identity["ro.cdma.home.operator.numeric"] != "310120",
        "system_partition_fits": 0 < expanded <= cap,
        "android_runtime_present": all((system / x).is_file() for x in
            ("bin/app_process32", "bin/servicemanager", "framework/framework.jar", "build.prop"))
    }
    report = dict(status="experimental system image; NOT FLASHABLE", checks=checks,
                  identity=identity, image_format=kind, image_bytes=image.stat().st_size,
                  expanded_bytes=expanded, partition_bytes=cap, image_sha256=digest(image),
                  candidate_vendor_files=candidate,
                  unverified=["inherited Volt vendor blobs and radio", "kernel module compatibility",
                              "stock /eri mount", "bootloader acceptance", "physical boot"])
    if a.stock_system:
        stock = inventory(a.stock_system)
        report["stock_comparison"] = {
            "stock_only": sorted(stock.keys()-candidate.keys()),
            "candidate_only": sorted(candidate.keys()-stock.keys()),
            "identical": sorted(k for k in stock.keys() & candidate.keys() if stock[k] == candidate[k]),
            "different": sorted(k for k in stock.keys() & candidate.keys() if stock[k] != candidate[k])
        }
    (a.report / "system-audit.json").write_text(json.dumps(report, indent=2)+"\n")
    print(json.dumps({k:v for k,v in report.items() if k != "candidate_vendor_files"}, indent=2))
    print("Inventoried vendor/module files:", len(candidate))
    if not all(checks.values()):
        raise SystemExit("System image validation failed")

if __name__ == "__main__":
    main()
