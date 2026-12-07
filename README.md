# LG Lucid 3 (VS876) — LineageOS 14.1 research port

**Not flashable. No successful build or boot has been demonstrated.** Target: Verizon LG Lucid 3 (VS876 / x5_vzw / x5), Android 7.1.2, ARM32 MSM8226. The LG Volt LS740 is an upstream reference, not a compatible ROM.

This project uses the [original Volt manifest](https://github.com/ShapeShifter499/LG_Volt-LineageOS_Manifest/tree/cm-14.1) and [LineageOS cm-14.1](https://github.com/LineageOS/android/tree/cm-14.1). Source licenses remain with their authors. No stock device dumps, private identifiers or credentials belong in this public repository.

## Build strategy

1. Run the manual source audit in Actions to check legacy refs and actual runner capacity.
2. Reproduce a Volt baseline on an adequately provisioned Linux x86-64 builder (Java 8, Python 2, at least 200 GiB free; 16–32 GiB RAM recommended). This is a reference build only, not a VS876 ROM.
3. Validate the VS876 kernel/DTB, vendor blobs, radio and init differences; then compile the actual port.
4. Verify bootloader acceptance before any device write. Keep stock aboot, LAF, boot, recovery and modem partitions backed up locally.

No workflow should flash a device or automatically start a paid runner. The normal GitHub-hosted runner is appropriate for auditing sources, not a guaranteed full Android build.

## Known blockers

The original Volt kernel tree contains Sprint x5 device trees and config. Its custom boot image makefile selects msm8226-x5_spr_us explicitly. The Volt init sets LG-LS740 and a Sprint fingerprint; radio properties also target Sprint. The VS876 kernel/DTB and HAL compatibility have not been established. A successful baseline compile does not resolve these differences or the locked bootloader. Do not flash generated images.
