# How Talos can boot a diskless CM5 over the network

Research for [#421](https://github.com/Syndic/unnatural_designs/issues/421), on the map
[#420](https://github.com/Syndic/unnatural_designs/issues/420). Sources were read on 2026-12-18 and
are pinned to the tag or commit read; the [Sources](#sources) section lists them. Terms (node, NAS,
dev cluster, prod cluster) are used as the map's glossary defines them.

Hardware in question: Raspberry Pi CM5 Lite (BCM2712 SoC, RP1 I/O chip, no eMMC) on a carrier with
1 GbE from the RP1's Ethernet MAC. Talos Linux is the chosen OS.

## Answer in brief

- **Getting the Talos kernel and initramfs onto a node over the network is possible, by one route
  only: the CM5's own EEPROM bootloader.** It can fetch boot files over TFTP (boot mode `0x2`) or
  fetch one signed ramdisk over HTTP (boot mode `0x7`), and then starts a Linux kernel directly.
  The Talos kernel needs repackaging first, because Talos ships it as an EFI zboot image, and the
  Pi firmware loads only a plain or gzip-compressed kernel.
- **Sidero's `booter`, iPXE, Image Factory's PXE endpoint and netboot.xyz are ruled out on the
  CM5.** Every one of them needs an arm64 UEFI firmware with a working network driver, and nothing
  provides that on the Pi 5 family: the Pi 5 EDK2 port is archived with RP1 Ethernet listed as not
  working, and U-Boot has no RP1 Ethernet driver.
- **A network boot does not make a Talos node diskless.** On bare metal, Talos always places the
  `STATE` and `EPHEMERAL` volumes as XFS partitions on a block device, and has no tmpfs fallback,
  up to and including the current `main` branch. Running entirely from RAM is an open feature
  request ([siderolabs/talos#11317]). The NAS cannot stand in over iSCSI, because the `iscsid`
  extension service depends on the CRI service, and CRI's state lives on `EPHEMERAL`.
- **So the destination "every node boots from the NAS and keeps no local storage" cannot be met
  with Talos as it ships today.** The decision this forces, and the options for it, are under
  [What this means for the map](#what-this-means-for-the-map).

## 1. The CM5 bootloader's network boot

On the Pi 4 and 5 families, network boot is implemented in the second-stage bootloader in the SPI
EEPROM, not in the boot ROM ([boot-net], first paragraphs). It is configured by the EEPROM settings
in [eeprom-bootloader]. The CM5 has no eMMC, so the EEPROM config is the only boot policy a node
carries.

### `BOOT_ORDER`

`BOOT_ORDER` is read one nibble at a time from the least significant end ([eeprom-bootloader],
`BOOT_ORDER`). The relevant modes are `0x1` SD card, `0x2` network (TFTP), `0x6` NVMe, `0x7` HTTP,
and `0xf` restart from the first mode. `0xf21` (SD, then network, then repeat) is a documented
example. `NET_BOOT_MAX_RETRIES` sets how many times network boot is retried before moving on, and
`-1` means forever. `DHCP_TIMEOUT` (default 45 s) and `TFTP_FILE_TIMEOUT` (default 30 s per file)
bound each attempt.

### TFTP boot (`0x2`)

The bootloader asks for an address over DHCP, then loads its files from "the DHCP or statically
defined TFTP server" ([bootflow-eeprom], second-stage flow).

- **Server address.** It comes from the DHCP reply's server address, unless `TFTP_IP` is set in the
  EEPROM, which overrides it. Raspberry Pi gives the reason for `TFTP_IP`: a plain TFTP server can
  then be used "where broadband router is the DHCP server" ([eeprom-bootloader], `TFTP_IP`). If
  `TFTP_IP`, `CLIENT_IP` and `SUBNET` are all set, DHCP is skipped entirely (same page, "Static IP
  address configuration").
- **The PXE vendor option.** The bootloader matches a PXE option 43 string, `Raspberry Pi Boot` by
  default, which `PXE_OPTION43` can change ([eeprom-bootloader], `PXE_OPTION43`). Raspberry Pi's
  own server tutorial leaves the router as the DHCP server. It adds dnsmasq on the same segment as
  a proxyDHCP with `dhcp-range=<broadcast>,proxy` and `pxe-service=0,"Raspberry Pi Boot"`, and
  dnsmasq also serves TFTP ([tutorial], "Configure a network boot server"). The documentation does
  not say whether a Pi 5 accepts a server address from an ordinary DHCP reply that carries no
  option 43, and this research did not establish it. `TFTP_IP` and the proxyDHCP setup each avoid
  the question.
- **Per-node directories.** File names are prefixed with a per-device directory, chosen by
  `TFTP_PREFIX`: `0` is the serial number (the default), `1` a fixed string from
  `TFTP_PREFIX_STR`, and `2` the MAC address. If the prefixed directory does not hold the expected
  boot file, the prefix is dropped and files come from the TFTP root ([eeprom-bootloader],
  `TFTP_PREFIX`). That page still names `start4.elf` as the file checked. On the Pi 5 the check is
  for `config.txt`, or for `boot.img` under signed boot, per the 2026-09-10 Pi 5 bootloader release
  note "Fix TFTP signed booting" ([rpi-eeprom 2712 notes]).
- **Client identity.** The DHCP client GUID (option 97) defaults to a structured value: a FourCC
  (`RPi5` on the Pi 5 family), the board revision, the low 4 bytes of the MAC and the serial number
  ([eeprom-bootloader], `DHCP_OPTION97`). A DHCP or TFTP server can therefore tell nodes apart
  without relying on the MAC's vendor prefix.
- **Large files.** A Talos arm64 initramfs is about 82 MiB ([talos v1.14.8 release], asset
  `initramfs-arm64.xz`). TFTP's 16-bit block counter limits a transfer to 65,535 blocks, which is
  32 MiB at 512-byte blocks. The bootloader asks for 1024-byte blocks with RFC 2348 when the server
  supports them ([rpi-eeprom 2711 notes], "TFTP now uses RFC2348 blksize option"), which raises the
  limit only to 64 MiB. Larger files load only on a Pi 5 bootloader from 2025-09-23 or later, which
  lets the block counter roll over to 0 ([rpi-eeprom 2712 notes], "Fix TFTP to allow larger
  files"; [rpi-eeprom#720]).

### HTTP boot (`0x7`)

HTTP boot fetches exactly two files, `boot.img` and `boot.sig`, from
`http://<HTTP_HOST>:<HTTP_PORT>/<HTTP_PATH>/` ([eeprom-bootloader], `HTTP_HOST`, `HTTP_PATH`).
`boot.img` is a ramdisk holding a whole boot filesystem, with a recommended format of plain FAT32
and no MBR ([boot-http]; [config-txt-boot], `boot_ramdisk`).

- **Every HTTP download must be signed.** The EEPROM's built-in key verifies only Raspberry Pi's
  own server. To boot from your own server, you add your public key to the EEPROM image and sign
  each `boot.img` with your private key. Applying a public EEPROM update afterwards removes that
  key, so it has to be added again ([boot-http], "Keys").
- **Size limit.** A ramdisk can be at most 180 MB on the Pi 4 and later ([config-txt-boot],
  `boot_ramdisk`). Kernel, initramfs and device trees fit, but not with much room to spare.
- **Transport.** With a custom `HTTP_HOST` the download is plain HTTP on port 80. HTTPS needs a
  custom CA certificate embedded in the EEPROM, plus `HTTP_CACERT_HASH` ([boot-http],
  "Certificates"). HTTP redirects are disabled by default from the 2026-10-21 Pi 5 bootloader
  ([rpi-eeprom 2712 notes]).
- **No per-device prefix.** The path is whatever the EEPROM's `HTTP_PATH` says. A different image
  per node means a different EEPROM config per node. Per-node *Talos* configuration does not need
  this; see [section 5](#5-dhcp-options-each-path-depends-on).

On the TFTP path a `boot.img` may be unsigned: `boot_ramdisk` notes that unsigned images "can also
be useful to Network Boot" ([config-txt-boot]).

### What the bootloader hands off to

On the Pi 5 family the bootloader does not load `start.elf`. It "loads the Linux kernel",
because the bootloader embeds the equivalent of `start.elf` ([bootflow-eeprom], "Differences on
Raspberry Pi 5"). It reads `config.txt` and `cmdline.txt`, selects a device tree, and starts
whatever `kernel=` names, with any `initramfs` loaded after it ([config-txt-boot], `kernel`,
`initramfs`, `os_prefix`). A 64-bit kernel must be either an uncompressed image or a gzip archive
of one ([config-txt-boot], `arm_64bit`).

None of this is PXE in the PC sense: there is no network boot program, no UEFI, and no iPXE
stage. The bootloader fetches named files and boots Linux.

## 2. Talos on the Raspberry Pi 5 and CM5

### Status: an official overlay, ahead of the docs

- Sidero ships an `rpi_5` overlay. It is in the official overlay catalogue, pointing at
  `ghcr.io/siderolabs/sbc-raspberrypi:v0.3.1` ([overlays.yaml]). It first appeared in
  sbc-raspberrypi v0.1.8 on 2026-01-26 ("Raspberry Pi 5 Support", [sbc changelog]). The long-running
  request, [siderolabs/talos#7978], was closed with a Sidero maintainer saying it "is available in
  the latest versions".
- The Talos docs lag behind. The v1.14 Raspberry Pi page covers `rpi_generic` only, and says it has
  been "officialy tested on the Raspberry Pi 4" ([talos rpi docs]). No Sidero source read here
  states that the CM5 has been tested. The overlay builds every `bcm2712*.dtb` in the Raspberry Pi
  kernel tree ([dtb pkg.yaml]), and that tree includes the CM5 Lite device trees
  (`bcm2712-rpi-cm5l-cm5io.dts`, `bcm2712-rpi-cm5l-cm4io.dts`; [rpi linux dts]).
- Pi 5 support is moving fast. sbc-raspberrypi v0.3.0 (2026-11-02) reworked the RP1 device tree
  "so on-board Ethernet, GPIO and USB keep working with Linux 7.3", and v0.3.1 (2026-12-16) fixed
  NVMe boot in U-Boot ([sbc changelog]).
- The Talos arm64 kernel has the Pi 5 drivers built in: `CONFIG_MISC_RP1`, `CONFIG_PINCTRL_RP1`,
  `CONFIG_COMMON_CLK_RP1` and `CONFIG_MACB` (the RP1 Ethernet MAC) are all `=y` ([kernel config]).
  The overlay adds no kernel modules. It contributes the boot files listed next, plus kernel
  arguments.

### What the overlay contains, and the boot chain it expects

The `rpi_5` installer copies the Pi 5 device trees and the `rpi_generic` `u-boot.bin` to the boot
partition, then writes a `config.txt` containing `kernel=u-boot.bin` ([rpi_5 main.go],
[rpi_5 config.txt]). It adds the kernel arguments `console=tty0`, `console=ttyAMA10,115200`,
`sysctl.kernel.kexec_load_disabled=1` and `talos.dashboard.disabled=1`. The image profile is a
raw disk image with GRUB as its bootloader ([rpi_5 profile]). The supported boot chain is
therefore:

> EEPROM bootloader → `config.txt` → U-Boot (as an EFI provider) → GRUB → Talos kernel and
> initramfs, read from the disk the image was written to.

### The Talos kernel is an EFI zboot image

The arm64 `vmlinuz` Talos ships is `arch/arm64/boot/vmlinuz.efi` ([kernel pkg.yaml]), built with
`CONFIG_EFI_ZBOOT=y` and `CONFIG_KERNEL_ZSTD=y` ([kernel config]). Linux describes EFI zboot as an
EFI application that carries the real kernel compressed. A non-EFI loader can boot it only if the
loader "implements the decompression algorithm" named in the zboot header ([efi Kconfig],
`EFI_ZBOOT`). The Pi firmware accepts only an uncompressed or gzip kernel (section 1), and the
payload here is zstd. That is why the overlay puts U-Boot in front: U-Boot supplies the EFI
environment the zboot image needs.

A network boot that skips U-Boot therefore has to repackage the kernel. The zstd payload would be
extracted from `vmlinuz.efi` and served uncompressed or re-gzipped. This follows from the sources
above, but it is untested here, and it is not a boot flow Sidero documents.

## 3. booter, iPXE and netboot.xyz

All three are iPXE-based, and on arm64 iPXE runs as a UEFI application.

- **booter** runs a proxyDHCP and serves iPXE binaries. For arm64 those are only `ipxe.efi` and
  `snp.efi` ([booter binaries.go]). It then hands each client an iPXE script that boots a Talos
  build from Image Factory's PXE endpoint ([booter handler.go], [booter options.go]). Its README
  asks for machines with "PXE boot enabled (both UEFI and legacy BIOS are supported)"
  ([booter README]).
- **Image Factory's PXE endpoint**, which booter uses, also serves iPXE scripts ([booter
  options.go]: `https://pxe.factory.talos.dev`).
- **netboot.xyz** publishes arm64 EFI iPXE builds, plus Raspberry Pi builds for the **Pi 4 only**
  ([netboot.xyz README], "Raspberry Pi iPXE Bootloaders"). The Pi build pairs EDK2's `RPi4`
  platform with iPXE's `snp.efi` ([netboot.xyz Makefile-rpi4]). netboot.xyz has a Talos menu entry
  ([netboot.xyz defaults]), but reaching it still requires iPXE.

**What blocks these on the CM5: no UEFI on a Pi 5 can drive its Ethernet.**

- The Pi 5 EDK2 port, `worproject/rpi5-uefi`, carries an "End of support notice" and says it "is no
  longer maintained and has been archived". Its peripheral table lists **RP1 Ethernet: Not
  working** ([rpi5-uefi README]). `snp.efi` uses the firmware's network driver, so it would have no
  NIC.
- U-Boot does provide UEFI, but has no RP1 Ethernet support. Its Raspberry Pi board doc lists no Pi
  5 ([u-boot rpi doc]). `rpi_arm64_defconfig`, which Talos builds its U-Boot from
  ([sbc u-boot pkg.yaml]), enables only `CONFIG_BCMGENET` for Ethernet, the Pi 4's MAC
  ([u-boot defconfig]). The v2026.10 source tree has RP1 only in imported upstream device trees,
  with no driver.
- iPXE's own arm64 NIC drivers (`netboot.xyz-arm64.efi`, [netboot.xyz README]) still need UEFI to
  start them. The only Pi 5 UEFI is the archived port above. Whether iPXE has a Cadence GEM/MACB
  driver that could reach RP1 behind PCIe was not checked, because there is nothing to load iPXE
  from.

These paths are ruled out for the CM5 until a maintained Pi 5 UEFI with working RP1 Ethernet
exists. One consequence: if booter's proxyDHCP runs on the nodes' network segment, it answers the
nodes' PXE-flavoured DHCP requests too. The Pi bootloader sends a `PXEClient` vendor class
([boot-net], which shows a Pi 3 trace). How a Pi 5 reacts to booter's offer was not tested.

## 4. The root filesystem on each path

**Talos's root filesystem is in RAM on every path.** The rootfs is a read-only squashfs "mounted
as a loop device into memory", and runtime state lives on tmpfs ([talos architecture]). There is
no NFS-root or iSCSI-root boot mode for the OS itself. The kernel has `CONFIG_ROOT_NFS=y`
([kernel config]), but Talos's init boots its own squashfs and does not use a kernel-mounted root.

**What does not fit in RAM is `STATE` and `EPHEMERAL`.**

- In Talos v1.14.8, outside a container, `STATE` (machine config) and `EPHEMERAL` (`/var`: container
  images and state, kubelet, etcd, logs) are both built as `VolumeTypePartition` with an XFS
  filesystem on a disk chosen by a disk selector. That selector defaults to the system disk
  (`GetStateVolumeTransformer`/`manageStateConfigPresent` and `GetEphemeralVolumeTransformer` in
  [system_volumes.go]). `v1.15.0-rc.0` and `main` (read 2026-12-18) are the same: the only
  non-partition type for `EPHEMERAL` is the in-container directory, and neither file mentions
  tmpfs.
- The docs agree. By default `EPHEMERAL` "is provisioned on the system disk", and `VolumeConfig`
  can move it only to another disk ([talos system volumes]).
- Sidero said this directly in 2022: "Talos doesn't support diskless operations. Talos can boot
  over the network, but it still requires a system disk that it's going to own"
  ([siderolabs/talos#5317]).
- A RAM-only netboot mode is an open request, [siderolabs/talos#11317]. A Sidero maintainer said it
  needs a missing piece: "support for provisioning volumes using `tmpfs` (EPHEMERAL/STATE)". It was
  "still missing in 1.11", would not be in 1.12, and was "still on our radar" with "no promises".
  It has no newer maintainer comment, and the bot marked it stale on 2026-12-15.
- Without machine config, a network-booted Talos starts in maintenance mode ([talos pxe docs]).
  That is enough to install onto a disk, but not to run a Kubernetes node.

**The NAS cannot serve as that block device with stock Talos.**

- **iSCSI.** The kernel has the initiator (`CONFIG_ISCSI_TCP=y`, [kernel config]), but the session
  is driven by the `iscsi-tools` extension's `iscsid` service, which `depends: service: cri`
  ([iscsid.yaml]). CRI keeps its state on `EPHEMERAL` (the `CRI` volume is a directory under it by
  default, [talos system volumes]). An iSCSI disk can only appear after `EPHEMERAL` already exists,
  so it cannot host `EPHEMERAL`. A request for iSCSI auto-login at boot was closed as stale without
  being implemented ([siderolabs/extensions#328]). iSCSI remains the usual route for Kubernetes
  *persistent volumes* through a CSI driver, once a node is up.
- **NFS** can be mounted by workloads through a CSI driver, but is not a volume type Talos can put
  `STATE` or `EPHEMERAL` on ([talos system volumes]; [talos external volumes], where the only
  external type is virtiofs, and "External volumes are not available on bare metal machines").
- **NVMe over TCP** is built into the kernel (`CONFIG_NVME_TCP=y`, [kernel config]). This research
  found no Talos mechanism that connects a namespace before volumes are provisioned. That is an
  absence of evidence, not a confirmed blocker.

| Path | What is in RAM | Where `STATE` / `EPHEMERAL` go |
| --- | --- | --- |
| EEPROM TFTP or HTTP → Talos kernel directly | Talos squashfs from the initramfs | Needs a local block device. None exists on a CM5 Lite with no NVMe or SD |
| EEPROM → U-Boot → GRUB (the overlay's chain) | Same | System disk the image was installed to |
| UEFI → iPXE / booter / netboot.xyz | (ruled out, section 3) | (ruled out) |

## 5. DHCP options each path depends on

| Path | DHCP from the UniFi gateway | Extra DHCP-side service |
| --- | --- | --- |
| TFTP with `TFTP_IP` in EEPROM | Address only. A reservation per node is useful | TFTP server only |
| TFTP via proxyDHCP | Address only | dnsmasq on the same segment: `dhcp-range=<bcast>,proxy`, `pxe-service=0,"Raspberry Pi Boot"`, TFTP ([tutorial]) |
| TFTP via the gateway itself | Server address (next-server / option 66), and option 43 `Raspberry Pi Boot` if the Pi requires it (unsettled, section 1) | TFTP server only |
| TFTP, fully static (`TFTP_IP` + `CLIENT_IP` + `SUBNET`) | None during firmware load ([eeprom-bootloader]) | TFTP server only |
| HTTP boot (`0x7`) | Address and DNS (if `HTTP_HOST` is a name) | HTTP server holding a signed `boot.img` and `boot.sig` |
| iPXE family | (ruled out, section 3) | (ruled out) |

Once the kernel is running, Talos uses ordinary DHCP for its own address, and needs no boot
options. Per-node Talos configuration does not need per-node boot files either. The `talos.config=`
kernel argument may carry `${mac}`, `${hostname}`, `${uuid}` or `${serial}` in its query string,
substituted at boot ([talos kernel args], `talos.config`). One shared boot directory or `boot.img`
can therefore serve every node, with a config server choosing the machine config by MAC. The
`${uuid}` and `${serial}` variables are SMBIOS values. An arm64 kernel normally gets SMBIOS tables
through UEFI, which a Pi booted straight from its firmware does not have (an inference, not
tested), so `${mac}` is the dependable key. The PXE guide also lists the kernel arguments Talos
needs on first boot: `talos.platform=metal`, `slab_nomerge` and `pti=on` ([talos pxe docs]).

Which UniFi DHCP fields exist (network boot server and filename, custom options) was not verified
here. Both of the first two rows avoid any gateway change.

## Viable paths, and what rules others out

| # | Path | Boots Talos? | Runs a Kubernetes node with no local disk? | What it needs |
| --- | --- | --- | --- | --- |
| A | EEPROM TFTP (`0x2`) → repackaged Talos kernel + initramfs | Yes, in principle (untested) | **No**: `STATE`/`EPHEMERAL` need a block device (section 4) | Bootloader ≥ 2025-09-23; `BOOT_ORDER` with `2`; `TFTP_IP` or a proxyDHCP; a TFTP server with `config.txt`, `cmdline.txt`, the CM5 DTBs and overlays from `sbc-raspberrypi`, the kernel extracted from `vmlinuz.efi`, and an Image Factory initramfs |
| B | EEPROM HTTP (`0x7`) → signed `boot.img` | Yes, in principle (untested) | **No**, same reason | As A, packed into one FAT image of ≤ 180 MB. Your own key in every node's EEPROM, re-added after each EEPROM update. Every image signed |
| C | UEFI → iPXE / booter / Image Factory PXE / netboot.xyz | **No** | No | Blocked: no maintained Pi 5 UEFI, and none with working RP1 Ethernet (section 3) |
| D | Network boot (A or B) into maintenance mode, then install Talos to local media | Yes | Not diskless: needs one local device per node | A or B, plus local storage such as microSD (the carrier has a slot), NVMe or USB. With `BOOT_ORDER=0xf21` a blank card falls through to the network and reinstalls, so a node can be rebuilt from bare metal without hand steps |

## What this means for the map

The map's destination says every node "network-boots from the NAS and keeps its persistent storage
there", with no NVMe by choice, and Talos is settled. The sources above put those two in conflict.
Network boot gets Talos into RAM, but Talos will not run kubelet, containerd or etcd without a
local partition for `STATE` and `EPHEMERAL`, and the NAS cannot provide one at that stage. The
choice belongs to the owner, and these are the options the research leaves:

1. **Add a small local device per node for `STATE`/`EPHEMERAL` only.** The NAS keeps workload data
   (PVs over NFS or iSCSI CSI), and boot can stay on the network (path A/B plus a `VolumeConfig`
   disk selector) or move to that device (path D). microSD needs no new slot but brings endurance
   questions, especially for etcd on control-plane nodes. That would be a separate ticket.
2. **Keep the nodes diskless and change the OS.** A distribution that runs from RAM or NFS root
   would satisfy the destination, but would undo a decision settled at charting.
3. **Wait for [siderolabs/talos#11317].** It has no milestone and no commitment.

Open points that a prototype on one node would settle, whichever option is chosen:

- Whether the Pi 5 bootloader boots the extracted Talos kernel plus initramfs with the CM5 Lite
  device tree on this carrier, and which `kernel`, `initramfs` and `device_tree` lines
  `config.txt` needs.
- Whether a Pi 5 accepts a TFTP server address from a DHCP reply that has no option 43.
- How long an 82 MiB initramfs takes over TFTP from the NAS, alone and with several nodes booting
  at once (this overlaps the map's "Not yet specified" item about the NAS over 1 GbE).

## Sources

Raspberry Pi documentation, at commit `691dd27` of `raspberrypi/documentation`:

- [eeprom-bootloader]: bootloader configuration (`BOOT_ORDER`, `TFTP_*`, `PXE_OPTION43`,
  `DHCP_OPTION97`, `HTTP_*`, static IP)
- [bootflow-eeprom]: EEPROM boot flow and Pi 5 differences
- [boot-http]: HTTP boot, keys, certificates
- [boot-net]: network boot flow (the Pi 3 boot ROM, and the pointer to the EEPROM for the Pi 4/5)
- [config-txt-boot]: `config.txt` boot options (`kernel`, `arm_64bit`, `initramfs`, `os_prefix`,
  `boot_ramdisk`)
- [tutorial]: network boot server tutorial (dnsmasq proxyDHCP)

Raspberry Pi bootloader and kernel source:

- [rpi-eeprom 2712 notes]: Pi 5 bootloader release notes, at `21f50c3`
- [rpi-eeprom 2711 notes]: Pi 4 bootloader release notes, at `21f50c3`
- [rpi-eeprom#720]: TFTP block counter rollover
- [rpi linux dts]: CM5 device trees in `raspberrypi/linux` `rpi-6.18.y` at `0ee8ea6`

Sidero / Talos:

- [overlays.yaml]: official overlay catalogue, at `98c7df5`
- [sbc changelog], [rpi_5 main.go], [rpi_5 config.txt], [rpi_5 profile], [dtb pkg.yaml],
  [sbc u-boot pkg.yaml]: `siderolabs/sbc-raspberrypi` at `v0.3.1`
- [system_volumes.go]: Talos `v1.14.8`
- [kernel config], [kernel pkg.yaml]: `siderolabs/pkgs` at `109fa05`
- [talos rpi docs], [talos pxe docs], [talos kernel args], [talos architecture],
  [talos system volumes], [talos external volumes]: `siderolabs/docs` at `4ce61fe` (v1.14 pages)
- [talos v1.14.8 release]: release assets and sizes
- [siderolabs/talos#5317], [siderolabs/talos#7978], [siderolabs/talos#11317]
- [iscsid.yaml]: `siderolabs/extensions` at `c711d46`; [siderolabs/extensions#328]
- [booter README], [booter binaries.go], [booter handler.go], [booter options.go]:
  `siderolabs/booter` at `c74c686`

Others:

- [efi Kconfig]: Linux `drivers/firmware/efi/Kconfig` (`EFI_ZBOOT`), at `6320ee8`
- [rpi5-uefi README]: `worproject/rpi5-uefi` at `a6135b0`
- [u-boot rpi doc], [u-boot defconfig]: U-Boot `v2026.10`
- [netboot.xyz README], [netboot.xyz Makefile-rpi4], [netboot.xyz defaults]:
  `netbootxyz/netboot.xyz` at `1615c01`

[eeprom-bootloader]: https://github.com/raspberrypi/documentation/blob/691dd2728542b8fe9942d92e195616a04547ee27/documentation/asciidoc/computers/raspberry-pi/eeprom-bootloader.adoc
[bootflow-eeprom]: https://github.com/raspberrypi/documentation/blob/691dd2728542b8fe9942d92e195616a04547ee27/documentation/asciidoc/computers/raspberry-pi/bootflow-eeprom.adoc
[boot-http]: https://github.com/raspberrypi/documentation/blob/691dd2728542b8fe9942d92e195616a04547ee27/documentation/asciidoc/computers/raspberry-pi/boot-http.adoc
[boot-net]: https://github.com/raspberrypi/documentation/blob/691dd2728542b8fe9942d92e195616a04547ee27/documentation/asciidoc/computers/raspberry-pi/boot-net.adoc
[config-txt-boot]: https://github.com/raspberrypi/documentation/blob/691dd2728542b8fe9942d92e195616a04547ee27/documentation/asciidoc/computers/config_txt/boot.adoc
[tutorial]: https://github.com/raspberrypi/documentation/blob/691dd2728542b8fe9942d92e195616a04547ee27/documentation/asciidoc/computers/remote-access/network-boot-raspberry-pi.adoc
[rpi-eeprom 2712 notes]: https://github.com/raspberrypi/rpi-eeprom/blob/21f50c3f080d2429ecb0d29f5a428ebb6c234dc8/firmware-2712/release-notes.md
[rpi-eeprom 2711 notes]: https://github.com/raspberrypi/rpi-eeprom/blob/21f50c3f080d2429ecb0d29f5a428ebb6c234dc8/firmware-2711/release-notes.md
[rpi-eeprom#720]: https://github.com/raspberrypi/rpi-eeprom/issues/720
[rpi linux dts]: https://github.com/raspberrypi/linux/tree/0ee8ea6879f3fb11df93ec906ccc37a7ef93fc1f/arch/arm64/boot/dts/broadcom
[overlays.yaml]: https://github.com/siderolabs/overlays/blob/98c7df54ecd4ea7394966fb2d2dd75f504d6387d/internal/overlays/overlays.yaml
[sbc changelog]: https://github.com/siderolabs/sbc-raspberrypi/blob/v0.3.1/CHANGELOG.md
[rpi_5 main.go]: https://github.com/siderolabs/sbc-raspberrypi/blob/v0.3.1/installers/rpi_5/src/main.go
[rpi_5 config.txt]: https://github.com/siderolabs/sbc-raspberrypi/blob/v0.3.1/installers/rpi_5/src/config.txt
[rpi_5 profile]: https://github.com/siderolabs/sbc-raspberrypi/blob/v0.3.1/profiles/rpi_5/rpi_5.yaml
[dtb pkg.yaml]: https://github.com/siderolabs/sbc-raspberrypi/blob/v0.3.1/artifacts/dtb/raspberrypi/pkg.yaml
[sbc u-boot pkg.yaml]: https://github.com/siderolabs/sbc-raspberrypi/blob/v0.3.1/artifacts/u-boot/pkg.yaml
[system_volumes.go]: https://github.com/siderolabs/talos/blob/v1.14.8/internal/app/machined/pkg/controllers/block/internal/volumes/volumeconfig/system_volumes.go
[kernel config]: https://github.com/siderolabs/pkgs/blob/109fa05f985fd51e3f05e71df738d661d65d6a2a/kernel/build/config-arm64
[kernel pkg.yaml]: https://github.com/siderolabs/pkgs/blob/109fa05f985fd51e3f05e71df738d661d65d6a2a/kernel/kernel/pkg.yaml
[talos rpi docs]: https://github.com/siderolabs/docs/blob/4ce61fe9be19f107a9650036d1725311717f6cdc/public/talos/v1.14/platform-specific-installations/single-board-computers/rpi_generic.mdx
[talos pxe docs]: https://github.com/siderolabs/docs/blob/4ce61fe9be19f107a9650036d1725311717f6cdc/public/talos/v1.14/platform-specific-installations/bare-metal-platforms/pxe.mdx
[talos kernel args]: https://github.com/siderolabs/docs/blob/4ce61fe9be19f107a9650036d1725311717f6cdc/public/talos/v1.14/reference/kernel.mdx
[talos architecture]: https://github.com/siderolabs/docs/blob/4ce61fe9be19f107a9650036d1725311717f6cdc/public/talos/v1.14/learn-more/architecture.mdx
[talos system volumes]: https://github.com/siderolabs/docs/blob/4ce61fe9be19f107a9650036d1725311717f6cdc/public/talos/v1.14/configure-your-talos-cluster/storage-and-disk-management/disk-management/system.mdx
[talos external volumes]: https://github.com/siderolabs/docs/blob/4ce61fe9be19f107a9650036d1725311717f6cdc/public/talos/v1.14/configure-your-talos-cluster/storage-and-disk-management/disk-management/external.mdx
[talos v1.14.8 release]: https://github.com/siderolabs/talos/releases/tag/v1.14.8
[siderolabs/talos#5317]: https://github.com/siderolabs/talos/issues/5317
[siderolabs/talos#7978]: https://github.com/siderolabs/talos/issues/7978
[siderolabs/talos#11317]: https://github.com/siderolabs/talos/issues/11317
[iscsid.yaml]: https://github.com/siderolabs/extensions/blob/c711d466d31931df4a87c63e4ed0a65954ac8d99/storage/iscsi-tools/iscsid.yaml
[siderolabs/extensions#328]: https://github.com/siderolabs/extensions/issues/328
[booter README]: https://github.com/siderolabs/booter/blob/c74c68677e2407fdbea959a612b112b2afcccd18/README.md
[booter binaries.go]: https://github.com/siderolabs/booter/blob/c74c68677e2407fdbea959a612b112b2afcccd18/internal/server/ipxe/binaries.go
[booter handler.go]: https://github.com/siderolabs/booter/blob/c74c68677e2407fdbea959a612b112b2afcccd18/internal/server/ipxe/handler.go
[booter options.go]: https://github.com/siderolabs/booter/blob/c74c68677e2407fdbea959a612b112b2afcccd18/internal/server/options.go
[efi Kconfig]: https://github.com/torvalds/linux/blob/6320ee84a35854bb5d2af67975857ffad33b4b23/drivers/firmware/efi/Kconfig
[rpi5-uefi README]: https://github.com/worproject/rpi5-uefi/blob/a6135b06d661b5f11bbf4bd742b42a1919b264dc/README.md
[u-boot rpi doc]: https://github.com/u-boot/u-boot/blob/v2026.10/doc/board/broadcom/raspberrypi.rst
[u-boot defconfig]: https://github.com/u-boot/u-boot/blob/v2026.10/configs/rpi_arm64_defconfig
[netboot.xyz README]: https://github.com/netbootxyz/netboot.xyz/blob/1615c01133ffcb08a9c5797093831ecca97b7d4b/README.md
[netboot.xyz Makefile-rpi4]: https://github.com/netbootxyz/netboot.xyz/blob/1615c01133ffcb08a9c5797093831ecca97b7d4b/roles/netbootxyz/templates/pipxe/Makefile-rpi4.j2
[netboot.xyz defaults]: https://github.com/netbootxyz/netboot.xyz/blob/1615c01133ffcb08a9c5797093831ecca97b7d4b/roles/netbootxyz/defaults/main.yml
