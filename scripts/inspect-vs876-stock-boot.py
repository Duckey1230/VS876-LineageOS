#!/usr/bin/env python3
"""Read-only inspection of a local stock VS876 boot dump; no device operations."""
import argparse
import gzip
import hashlib
import importlib.util
import json
import struct
from pathlib import Path

spec = importlib.util.spec_from_file_location("integration", Path(__file__).with_name("integrate-vs876-boot.py"))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

p = argparse.ArgumentParser()
p.add_argument("boot", type=Path)
p.add_argument("--output", type=Path, default=Path("vs876-stock-boot-report.json"))
a = p.parse_args()
data = a.boot.read_bytes()
profile = json.loads((Path(__file__).resolve().parents[1]/"device/vs876-kernel-profile.json").read_text())["stock_boot"]
digest = hashlib.sha256(data).hexdigest()
if digest != profile["sha256"]:
    raise SystemExit("Stock boot SHA-256 does not match the original recorded VS876 dump")
header, parts = module.layout.sections(data)
files = module.read_cpio(parts[1])
def read_text(raw):
    return raw.split(b"\0",1)[0].decode("ascii", "replace")
lines = {}
for name, (_, content) in files.items():
    if name.endswith(".rc") or name.startswith("fstab"):
        selected = [line.strip() for line in content.decode("utf-8","replace").splitlines()
                    if "/eri" in line or "/by-name/eri" in line or "/by-name/mpt" in line]
        if selected:
            lines[name] = selected
footer = data[header["padded_end"]:]
report = dict(stock_sha256=digest, header=header, board=read_text(data[48:64]),
              command_line=read_text(data[64:576])+read_text(data[608:1632]),
              footer_bytes=len(footer), footer_sha256=hashlib.sha256(footer).hexdigest(),
              nonzero_footer_bytes=sum(b!=0 for b in footer), mount_evidence=lines,
              note="Footer inspection does not prove bootloader acceptance. No modification or signing performed.")
a.output.write_text(json.dumps(report,indent=2)+"\n")
print(json.dumps(report,indent=2))
