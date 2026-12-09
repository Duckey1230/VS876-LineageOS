#!/usr/bin/env python3
"""Integrate audited VS876 kernel and adapted Android ramdisk for offline research."""
import argparse
import gzip
import hashlib
import importlib.util
import json
import re
import stat
import struct
import subprocess
from pathlib import Path

spec = importlib.util.spec_from_file_location("layout", Path(__file__).with_name("package-vs876-layout.py"))
layout = importlib.util.module_from_spec(spec)
spec.loader.exec_module(layout)
require, sha, single = layout.require, layout.sha, layout.single


def read_cpio(archive):
    raw = gzip.decompress(archive) if archive[:2] == b"\x1f\x8b" else archive
    pos, files = 0, {}
    while pos + 110 <= len(raw):
        require(raw[pos:pos+6] in (b"070701", b"070702"), "Invalid newc header")
        fields = [int(raw[pos+6+8*i:pos+14+8*i], 16) for i in range(13)]
        mode, size, nlen = fields[1], fields[6], fields[11]
        require(nlen > 0 and pos+110+nlen <= len(raw), "Bad CPIO name")
        namebytes = raw[pos+110:pos+110+nlen]
        require(namebytes[-1:] == b"\0", "Unterminated CPIO name")
        name = namebytes[:-1].decode("utf-8")
        if name.startswith("./"):
            name = name[2:]
        pos = layout.aligned(pos+110+nlen, 4)
        require(pos+size <= len(raw), "Truncated CPIO data")
        data = raw[pos:pos+size]
        pos = layout.aligned(pos+size, 4)
        if name == "TRAILER!!!":
            return files
        require(not name.startswith("/") and ".." not in name.split("/") and name not in files,
                "Unsafe or duplicate archive path")
        files[name] = (mode, data)
    raise ValueError("Missing CPIO trailer")


def main():
    p = argparse.ArgumentParser()
    for name in ("audit", "ramdisk", "tools", "output"):
        p.add_argument("--"+name, type=Path, required=True)
    a = p.parse_args()
    a.output.mkdir(parents=True, exist_ok=True)
    profile = json.loads(Path("device/vs876-kernel-profile.json").read_text())
    stock = profile["stock_boot"]
    device = json.loads(Path("device/vs876.json").read_text())
    audit = json.loads(single(a.audit, "boot-metadata.json").read_text())
    required_checks = {"arm_zimage_magic", "fdt_magic_and_size", "verizon_config", "model",
                       "compatible", "board_pairs", "qcdt_v2_id_coverage",
                       "kernel_and_dtb_below_boot_partition_size"}
    require(required_checks <= audit["checks"].keys() and all(audit["checks"].values()),
            "Kernel audit must pass")
    require(audit["stock_boot_parameters"] == stock, "Stock metadata changed since kernel audit")
    kernel, dtb = single(a.audit, "zImage"), single(a.audit, "vs876.dtb")
    k, d = kernel.read_bytes(), dtb.read_bytes()
    require(sha(k) == audit["kernel_sha256"] and sha(d) == audit["dtb_sha256"],
            "Audited kernel or DTB hash mismatch")
    ramdisk = single(a.ramdisk, "ramdisk.img")
    r = ramdisk.read_bytes()
    inventory = json.loads(single(a.ramdisk, "ramdisk-inventory.json").read_text())
    adaptation = json.loads(single(a.ramdisk, "source-adaptation.json").read_text())
    require(sha(r) == inventory["sha256"] and len(r) == inventory["bytes"],
            "Ramdisk artifact hash or size mismatch")
    require(not inventory["missing_startup_files"], "Ramdisk build missing startup files")
    require(layout.cpio_inventory(r) == inventory["inventory"], "Ramdisk inventory mismatch")
    files = read_cpio(r)
    required = {"init", "init.rc", "fstab.qcom", "init.qcom.rc", "ueventd.qcom.rc", "sepolicy"}
    require(required <= files.keys(), "Required startup files absent")
    for name in required:
        require(stat.S_ISREG(files[name][0]) and len(files[name][1]) > 0,
                f"Startup file is empty or not regular: {name}")
    mode, init = files["init"]
    require(mode & 0o111 and init[:6] == b"\x7fELF\x01\x01" and
            struct.unpack_from("<H", init, 18)[0] == 40, "init must be executable 32-bit ARM ELF")
    require(b"LG-VS876" in init and b"LG-LS740" not in init and b"x5_spr_us-user" not in init,
            "Compiled vendor init identity mismatch")
    fstab = files["fstab.qcom"][1].decode()
    actual = {}
    for line in fstab.splitlines():
        fields = line.split()
        if len(fields) >= 5 and not fields[0].startswith("#") and "/by-name/" in fields[0]:
            actual.setdefault(fields[1], set()).add(fields[0].rsplit("/", 1)[-1])
    expected_mounts = {"/"+m: p for m, p in profile["partition_mounts"].items()}
    unresolved = {m: {"expected": part, "actual": sorted(actual.get(m, set()))}
                  for m, part in expected_mounts.items() if actual.get(m) != {part}}
    require(set(unresolved) == set(adaptation["unresolved_mounts"]),
            "Built fstab differs from recorded source mount audit")
    page = stock["page_size"]
    expected = {tuple(x) for x in stock["board_ids"]}
    require(stock["qcdt_version"] == 2, "Unexpected QCDT version")
    dt_dir = a.output / "dtb-input"
    dt_dir.mkdir(exist_ok=True)
    (dt_dir / "vs876.dtb").write_bytes(d)
    qcdt = a.output / "dt.img"
    subprocess.run([str(a.tools/"dtbToolCM"), "-2", "-s", str(page), "-p", "/usr/bin/",
                    "-o", str(qcdt), str(dt_dir)+"/"], check=True)
    table = qcdt.read_bytes()
    entries = layout.qcdt_check(table, d, expected, page)
    # Use the existing common MSM8226 LineageOS command line, NOT a claim
    # that it matches stock. Leave enforcement enabled. No authentication footer.
    cmdline = ("console=ttyHSL0,115200,n8 androidboot.console=ttyHSL0 user_debug=31 "
               "msm_rtb.filter=0x37 androidboot.hardware=qcom androidboot.selinux=enforcing")
    temporary = a.output / "candidate.partial"
    subprocess.run(["python3", str(a.tools/"mkbootimg"), "--base", "0",
                    "--kernel_offset", stock["kernel_address"],
                    "--ramdisk_offset", stock["ramdisk_address"],
                    "--tags_offset", stock["tags_address"], "--pagesize", str(page),
                    "--kernel", str(kernel), "--ramdisk", str(ramdisk),
                    "--dt", str(qcdt), "--cmdline", cmdline, "--output", str(temporary)], check=True)
    blob = temporary.read_bytes()
    header, parts = layout.sections(blob)
    require(parts == [k, r, b"", table], "Boot image roundtrip differs from inputs")
    for field in ("kernel_address", "ramdisk_address", "tags_address"):
        require(header[field] == int(stock[field], 0), f"Incorrect {field}")
    require(header["page_size"] == page and header["padded_end"] == len(blob),
            "Wrong page size or unexpected trailing bytes")
    require(len(blob) < device["partition_bytes"]["boot"], "Boot partition exceeded")
    h = hashlib.sha1()
    for part in parts:
        h.update(part)
        h.update(struct.pack("<I", len(part)))
    require(blob[576:608] == h.digest().ljust(32, b"\0"), "Boot image ID mismatch")
    require(blob[64:576].split(b"\0", 1)[0].decode() == cmdline, "Command line roundtrip mismatch")
    report = dict(status="offline integrated Android boot candidate; NOT FLASHABLE",
                  boot_image_sha256=sha(blob), boot_image_bytes=len(blob),
                  boot_partition_bytes=device["partition_bytes"]["boot"], header=header,
                  kernel_sha256=sha(k), dtb_sha256=sha(d), ramdisk_sha256=sha(r),
                  ramdisk_entries=len(files), init_arm_elf=True, vendor_init_identity="LG-VS876",
                  qcdt_entries=entries, cmdline=cmdline, unresolved_mounts=unresolved,
                  unverified=["stock command line and second address", "bootloader authentication",
                              "kernel runtime memory layout", "Verizon vendor HALs and radio",
                              "matching Android system image", "physical hardware operation"])
    (a.output/"integration-report.json").write_text(json.dumps(report, indent=2)+"\n")
    temporary.rename(a.output/"VS876-INTEGRATED-RESEARCH-NOT-FLASHABLE.boot.img")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
