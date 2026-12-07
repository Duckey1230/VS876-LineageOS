#!/usr/bin/env python3
"""Read-only source and target audit; never interacts with a phone."""
import json
import pathlib
import subprocess
import xml.etree.ElementTree as ET

root = pathlib.Path(__file__).resolve().parents[1]
profile = json.loads((root / "device/vs876.json").read_text())
manifest = ET.parse(root / "manifests/lg_volt.xml").getroot()
sources = [("LineageOS/android", "cm-14.1")]
sources += [(p.attrib["name"], p.attrib["revision"]) for p in manifest.findall("project")]
failed = []
for name, ref in sources:
    url = "https://github.com/" + name + ".git"
    cmd = ["git", "ls-remote", "--exit-code", url, "refs/heads/" + ref]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        print(name, ref, result.stdout.strip() if result.returncode == 0 else "FAILED", flush=True)
        if result.returncode:
            failed.append(name)
    except subprocess.TimeoutExpired:
        failed.append(name)
        print(name, "TIMEOUT", flush=True)
print("Target:", profile["model"], profile["product"])
print("Known blockers:", "; ".join(profile["unresolved"]))
if failed:
    raise SystemExit("Missing/unreachable refs: " + ", ".join(failed))
print("Reference source refs available; this does not establish device compatibility.")
