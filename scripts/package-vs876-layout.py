#!/usr/bin/env python3
"""Offline boot-image format experiment. Never flash the output."""
import argparse
import gzip
import hashlib
import json
import re
import struct
import subprocess
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def aligned(n, page):
    return (n + page - 1) // page * page


def single(root, name):
    files = list(root.rglob(name))
    require(len(files) == 1, f"Expected one {name}: {files}")
    return files[0]


def sections(image):
    require(image[:8] == b"ANDROID!", "Missing Android boot magic")
    ks, ka, rs, ra, ss, sa, ta, page, ds, osver = struct.unpack_from("<10I", image, 8)
    require(page >= 2048 and page <= 131072 and not page & (page - 1),
            "Unexpected page size")
    pos = page
    parts = []
    for size in (ks, rs, ss, ds):
        require(pos + size <= len(image), "Truncated boot section")
        parts.append(image[pos:pos + size])
        pos += aligned(size, page)
    require(pos <= len(image), "Truncated padding")
    return dict(kernel_address=ka, ramdisk_address=ra, second_address=sa,
                tags_address=ta, page_size=page, os_version=osver,
                sizes=[ks, rs, ss, ds], padded_end=pos), parts


def qcdt_check(table, dtb, expected, page):
    magic, version, count = struct.unpack_from("<4sII", table)
    require(magic == b"QCDT" and version == 2, "Incorrect QCDT format")
    require(count == len(expected), "Incorrect QCDT entry count")
    require(12 + 24 * count + 4 <= len(table), "Truncated QCDT")
    entries = [struct.unpack_from("<6I", table, 12 + i * 24) for i in range(count)]
    require({e[:4] for e in entries} == expected, "QCDT IDs differ from stock")
    require(struct.unpack_from("<I", table, 12 + count * 24)[0] == 0,
            "Missing QCDT terminator")
    for *ids, offset, size in entries:
        require(offset >= aligned(12 + count * 24 + 4, page)
                and offset % page == 0 and size % page == 0
                and len(dtb) <= size and offset + size <= len(table),
                "Invalid QCDT block bounds")
        require(table[offset:offset + len(dtb)] == dtb, "QCDT DTB mismatch")
        require(not any(table[offset + len(dtb):offset + size]), "Nonzero DTB padding")
    return entries


def cpio_inventory(archive):
    raw = gzip.decompress(archive) if archive[:2] == b"\x1f\x8b" else archive
    pos = 0
    records = []
    while pos + 110 <= len(raw):
        require(raw[pos:pos + 6] in (b"070701", b"070702"), "Not newc CPIO")
        fields = [int(raw[pos + 6 + 8*i:pos + 14 + 8*i], 16) for i in range(13)]
        mode, size, namesize = fields[1], fields[6], fields[11]
        require(namesize > 0 and pos + 110 + namesize <= len(raw), "Invalid CPIO name")
        name = raw[pos + 110:pos + 110 + namesize - 1].decode("utf-8", "replace")
        pos = aligned(pos + 110 + namesize, 4)
        require(pos + size <= len(raw), "Truncated CPIO file")
        data = raw[pos:pos + size]
        pos = aligned(pos + size, 4)
        if name == "TRAILER!!!":
            return records
        markers = []
        if re.search(r"(^|/)(init.*\.rc|fstab.*|.*\.prop)$", name):
            markers = sorted({m.decode().lower() for m in re.findall(
                rb"(?i)\b(?:sprint|verizon|ls740|vs876|x5_spr_us|x5_vzw|pn544|pn547|eri)\b", data)})
        records.append(dict(path=name, mode=oct(mode), size=size, sha256=sha(data),
                            carrier_or_hardware_markers=markers))
    raise ValueError("No CPIO trailer")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--audit", type=Path, required=True)
    p.add_argument("--tools", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--reference", type=Path)
    a = p.parse_args()
    a.output.mkdir(parents=True, exist_ok=True)
    profile = json.loads(Path("device/vs876-kernel-profile.json").read_text())["stock_boot"]
    device = json.loads(Path("device/vs876.json").read_text())
    report = json.loads(single(a.audit, "boot-metadata.json").read_text())
    required = {"arm_zimage_magic", "fdt_magic_and_size", "verizon_config", "model",
                "compatible", "board_pairs", "qcdt_v2_id_coverage",
                "kernel_and_dtb_below_boot_partition_size"}
    require(required <= report["checks"].keys() and all(report["checks"].values()),
            "Prior metadata audit must pass")
    kernel = single(a.audit, "zImage")
    dtb = single(a.audit, "vs876.dtb")
    k, d = kernel.read_bytes(), dtb.read_bytes()
    require(sha(k) == report["kernel_sha256"] and sha(d) == report["dtb_sha256"],
            "Artifact hashes do not match audit")
    page = profile["page_size"]
    expected = {tuple(x) for x in profile["board_ids"]}
    require(profile["qcdt_version"] == 2, "Unexpected stock QCDT version")
    dt_dir = a.output / "dtb-input"
    dt_dir.mkdir(exist_ok=True)
    (dt_dir / "vs876.dtb").write_bytes(d)
    qcdt = a.output / "dt.img"
    subprocess.run([str(a.tools / "dtbToolCM"), "-2", "-s", str(page),
                    "-p", "/usr/bin/", "-o", str(qcdt), str(dt_dir) + "/"], check=True)
    table = qcdt.read_bytes()
    entries = qcdt_check(table, d, expected, page)

    # Deliberately omit /init: this is a layout fixture, NOT a bootable Android ramdisk.
    # The real Verizon ramdisk requires adapting init, fstab, SELinux and vendor services.
    marker = b"VS876 layout experiment only. No init. Do not flash.\n"
    def record(name, data, mode):
        n = name.encode() + b"\0"
        vals = (1, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(n), 0)
        header = b"070701" + b"".join(f"{v:08x}".encode() for v in vals) + n
        header += b"\0" * (-len(header) % 4)
        return header + data + b"\0" * (-len(data) % 4)
    ramdisk = a.output / "layout-only-ramdisk.cpio.gz"
    ramdisk.write_bytes(gzip.compress(record("NOT-FLASHABLE.txt", marker, 0o100644) +
                                      record("TRAILER!!!", b"", 0), mtime=0))
    image = a.output / "VS876-LAYOUT-ONLY-NOT-FLASHABLE.boot.img"
    subprocess.run(["python3", str(a.tools / "mkbootimg"), "--base", "0",
                    "--kernel_offset", profile["kernel_address"],
                    "--ramdisk_offset", profile["ramdisk_address"],
                    "--tags_offset", profile["tags_address"],
                    "--pagesize", str(page), "--kernel", str(kernel),
                    "--ramdisk", str(ramdisk), "--dt", str(qcdt),
                    "--board", "VS876-TEST", "--output", str(image)], check=True)
    blob = image.read_bytes()
    header, parts = sections(blob)
    for field in ("kernel_address", "ramdisk_address", "tags_address"):
        require(header[field] == int(profile[field], 0), f"Incorrect {field}")
    require(header["page_size"] == page and header["padded_end"] == len(blob),
            "Incorrect image layout or unexpected footer")
    require(parts == [k, ramdisk.read_bytes(), b"", table], "Boot roundtrip mismatch")
    h = hashlib.sha1()
    for part in parts:
        h.update(part)
        h.update(struct.pack("<I", len(part)))
    require(blob[576:608] == h.digest().ljust(32, b"\0"), "Incorrect Android image ID")
    require(len(blob) < device["partition_bytes"]["boot"], "Boot partition exceeded")
    inventory = cpio_inventory(parts[1])
    require([x["path"] for x in inventory] == ["NOT-FLASHABLE.txt"], "Unexpected fixture contents")
    result = dict(status="layout verified only; deliberately nonbootable",
                  boot_image_sha256=sha(blob), boot_image_bytes=len(blob),
                  partition_bytes=device["partition_bytes"]["boot"], header=header,
                  qcdt_entries=entries, ramdisk_inventory=inventory,
                  unverified=["real VS876 Android ramdisk", "stock command line and second address",
                              "bootloader authentication", "physical boot", "vendor HALs"])
    if a.reference:
        ref = single(a.reference, "boot.img")
        ref_header, ref_parts = sections(ref.read_bytes())
        result["volt_reference"] = dict(header=ref_header, ramdisk_sha256=sha(ref_parts[1]),
                                        ramdisk_inventory=cpio_inventory(ref_parts[1]),
                                        warning="Sprint reference only; not used in VS876 image")
    (a.output / "packaging-report.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "volt_reference"}, indent=2))
    if "volt_reference" in result:
        print("Reference ramdisk inventory:", len(result["volt_reference"]["ramdisk_inventory"]), "entries")


if __name__ == "__main__":
    main()
