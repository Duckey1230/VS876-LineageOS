# VS876 hardware adaptation

The successful [Volt reference build](https://github.com/Duckey1230/VS876-LineageOS/actions/runs/47780565098) establishes the build environment only. It is not safe to install on a Lucid 3. Stock boot/recovery metadata was obtained from the user's firmware dumps; no raw images were committed.

The stock QCDT model is Qualcomm MSM 8926 x5vzw, unlike the Sprint x5sprus model. The stock ramdisk address is 0x01000000, not the Volt's 0x02000000. Stock init mounts the Verizon eri partition and uses different carrier configuration. The stock NFC/camera/charging config also differs.

A source mirror [elisam98/android_kernel_lge_x5](https://github.com/elisam98/android_kernel_lge_x5/tree/cda99fa90e3587c8e94ebb7c2fddf7ed102704e9) contains x5_vzw_defconfig and 11 Verizon-specific DTS/DTSI files. The reference Lineage kernel retains MACH_MSM8926_X5_VZW. The first porting trial copies Verizon-specific DTS files and selects Verizon hardware options, retaining Lineage's shared kernel sources. The shared DTS bindings may differ; the kernel compile is an experiment, not proof of hardware compatibility.

Next: compare compiled DTB with stock, review drivers and boot parameters, extract/compare vendor HAL inventory from VS876 system.img locally, adapt the Android device tree and carrier properties, and establish bootloader acceptance. Never overwrite aboot, LAF, radio, EFS or other critical partitions. No flashable VS876 image is produced by the kernel workflow.
