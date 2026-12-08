#!/usr/bin/env python3
"""Generate an experimental Verizon kernel config using the two pinned source trees."""
from pathlib import Path
import argparse
import re
import shutil

p = argparse.ArgumentParser()
p.add_argument("lineage", type=Path)
p.add_argument("stock", type=Path)
args = p.parse_args()
lg, stock = args.lineage, args.stock
config = lg / "arch/arm/configs/x5_cyanogenmod_defconfig"
source = config.read_text()
# Explicit board/hardware choices from LG's x5_vzw_defconfig; preserve Android features.
enabled = [
    "MACH_MSM8926_X5_VZW", "LGE_PM_BATTERY_CAPACITY_2440mAh",
    "LGE_PM_VZW_CHARGING_TEMP_SCENARIO", "LGE_PM_VZW_FAST_CHG",
    "HI543", "HI707", "BU52033NVX_CARKIT",
    # Stock Verizon fast charging calls the USB autorun event implementation.
    "USB_G_LGE_ANDROID_AUTORUN_VZW",
]
disabled = [
    "MACH_MSM8926_X5_SPR", "LGE_PM_BATTERY_CAPACITY_3000mAh",
    "LGE_PM_CHARGING_EXTERNAL_OVP", "IMX111", "IMX119", "IMX219",
    "LGE_NFC_PN544_C3", "LGE_NFC_MULTICORE_FASTBOOT", "LGE_NFC_PRESTANDBY",
    # Verizon board has no RF register read helper; stock omits this debug option.
    "WCNSS_REGISTER_DUMP_ON_BITE", "USB_G_LGE_ANDROID_AUTORUN_LGE",
]
# NFC driver naming differs between trees. Select the actual available Verizon family option.
nfc_kconfig = (lg / "drivers/nfc/Kconfig").read_text()
if re.search(r"(?m)^config LGE_NFC_PN547$", nfc_kconfig):
    enabled.append("LGE_NFC_PN547")
elif re.search(r"(?m)^config LGE_NFC_PN547_C2$", nfc_kconfig):
    enabled.append("LGE_NFC_PN547_C2")
else:
    raise SystemExit("Cannot identify PN547 driver option")
for key in enabled + disabled:
    source = re.sub(r"(?m)^(?:CONFIG_" + re.escape(key) + r"=.*|# CONFIG_" + re.escape(key) + r" is not set)\n?", "", source)
    source += ("CONFIG_" + key + "=y\n") if key in enabled else ("# CONFIG_" + key + " is not set\n")
# The Lineage Makefile references both Verizon board objects, but their source
# was removed from the Volt-focused tree. Restore the original Verizon files.
# Stock and Lineage Sprint board-init implementations differ only in the
# diagnostic feature guard; keep the original Verizon diagnostic guard.
board_dir = Path("arch/arm/mach-msm/lge")
for name in ("board-8926-x5-vzw.c", "board-8926-x5-vzw-gpiomux.c"):
    src = stock / board_dir / name
    dst = lg / board_dir / name
    if not src.is_file():
        raise SystemExit(f"Missing required Verizon board source: {src}")
    shutil.copy2(src, dst)
    print(f"Restored {dst.relative_to(lg)}")
# The Lineage WCNSS driver declares IRIS register helpers only with the
# optional register-dump feature, but reset paths call them unconditionally.
# Verizon lacks wcnss_rf_read_reg; keep the feature disabled and guard both
# call sites. Preserve ordinary debug logging, barriers and reset writes.
wireless = lg / "drivers/net/wireless/wcnss/wcnss_wlan.c"
wireless_source = wireless.read_text()
start = wireless_source.index("void wcnss_reset_intr(void)")
end = wireless_source.index("EXPORT_SYMBOL(wcnss_reset_fiq);", start)
reset_paths = wireless_source[start:end]
reset_paths, count = re.subn(
    r"(?m)^(\t+)if \(wcnss_get_mux_control\(\)\)\n\1\twcnss_log_iris_regs\(\);$",
    lambda m: "#ifdef CONFIG_WCNSS_REGISTER_DUMP_ON_BITE\n"
    + m.group(0) + "\n#endif",
    reset_paths,
)
if count != 2:
    raise SystemExit(f"Unexpected WCNSS reset call sites: {count}; expected 2")
wireless.write_text(wireless_source[:start] + reset_paths + wireless_source[end:])
print("Guarded both optional WCNSS IRIS debug calls; reset behavior preserved.")
# Copy Verizon-specific DTS. Do not overwrite shared Lineage common DTS or drivers.
relative = Path("arch/arm/boot/dts/msm8226-x5_vzw")
shutil.copytree(stock / relative, lg / relative, dirs_exist_ok=True)
# The older Verizon source uses the generic MSM8926 include. The pinned
# Lineage v1 include adds exactly the four SoC/revision pairs recorded in
# the stock VS876 QCDT v2 table, while keeping the shared LG reserve DTS.
# Only change the copied top-level Verizon DTS, not shared hardware files.
verizon_dts = lg / relative / "msm8226-x5.dts"
original = verizon_dts.read_text()
old_include = '../msm8226-lge-common/msm8926-lge.dtsi'
new_include = '../msm8226-lge-common/msm8926-v1-lge.dtsi'
if original.count(old_include) != 1:
    raise SystemExit("Unexpected Verizon common DTS include")
v1 = lg / "arch/arm/boot/dts/msm8926-v1.dtsi"
v1_match = re.search(r"qcom,msm-id\s*=\s*([^;]+);", v1.read_text())
if not v1_match:
    raise SystemExit("Missing MSM8926 v1 SoC IDs")
pairs = {tuple(int(x, 0) for x in group.split())
         for group in re.findall(r"<([^>]+)>", v1_match.group(1))}
if pairs != {(200, 0), (224, 0), (200, 0x10001), (224, 0x10001)}:
    raise SystemExit(f"Unexpected MSM8926 v1 SoC IDs: {pairs}")
verizon_dts.write_text(original.replace(old_include, new_include))
print("Selected MSM8926 v1 LG DTS; all four stock QCDT SoC/revision pairs match.")

# Make the default DTB refer to the new directory through an unambiguous top-level DTS.
dts = lg / "arch/arm/boot/dts/msm8226-x5-vs876.dts"
dts.write_text('/include/ "msm8226-x5_vzw/msm8226-x5.dts"\n')
source = re.sub(r'(?m)^CONFIG_BUILD_ARM_APPENDED_DTB_IMAGE_NAMES=.*$', 'CONFIG_BUILD_ARM_APPENDED_DTB_IMAGE_NAMES="msm8226-x5-vs876"', source)
(lg / "arch/arm/configs/vs876_lineage_defconfig").write_text(source)
print("Generated experimental vs876_lineage_defconfig and Verizon DTS. Compile-only, not flashable.")
