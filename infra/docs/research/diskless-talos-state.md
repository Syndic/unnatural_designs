# Where can a diskless Talos node keep its system state and etcd?

Research for [#422](https://github.com/Syndic/unnatural_designs/issues/422), feeding the grilling
ticket [#428](https://github.com/Syndic/unnatural_designs/issues/428). Checked against Talos
v1.14.8 (latest stable) and v1.15.0-rc.0 (source at tag `v1.15.0-rc.0`), the Talos arm64 kernel
config in `siderolabs/pkgs` `main`, and etcd v3.6 documentation, as of December 2026.

## Answer

**Talos has no diskless mode.** Every node, worker or control plane, needs a local, writable block
device that Talos has installed to, because:

- `STATE` (machine config, node identity) can only be provisioned on the *system disk*, and Talos
  defines the system disk as the disk carrying its `META` partition. It is not configurable.
- `EPHEMERAL` (`/var`: containerd, kubelet, logs and, by default, etcd) is always an XFS partition
  on a disk matched by a selector. If no disk matches, it never becomes ready, and CRI, kubelet and
  etcd, which all wait for it, never start.
- None of the network or memory routes reaches those two volumes: the iSCSI and NVMe-oF initiators
  only come up after `/var` exists, NFS mounts are user volumes under `/var/mnt`, tmpfs is offered
  only for user volumes, and Talos ignores RAM block devices.

Upstream tracks RAM-only operation ([siderolabs/talos#11317], [#11446], [PR #12631]), and the
install-on-boot prerequisite has shipped (v1.14 `UnattendedInstall`). Tmpfs `STATE` and
`EPHEMERAL` have not shipped in v1.14 or v1.15.0-rc.0, and no release is committed to.

So the options for this hardware all need a local device on the node, or move the control plane
off the CM5s:

| Option | `STATE` / `EPHEMERAL` | etcd | Main cost |
|---|---|---|---|
| A. microSD on every node | microSD | microSD | SD write latency and wear; etcd latency must be measured |
| B. microSD + small USB 3 SSD on control-plane nodes | microSD | dedicated `ETCD` partition on the USB SSD | buys 6 small drives (3 per cluster) |
| C. USB 3 SSD on every node | USB SSD | USB SSD | buys 9 drives; the cleanest Talos-native layout |
| D. Control plane as VMs on the NAS, CM5s as workers on microSD | VM disk (zvol) on the NAS; workers on microSD | zvol on the NAS | CM5s stop being control plane; etcd latency rides on the NAS pool's sync-write path |
| E. Wait for upstream tmpfs volumes | RAM | RAM | not available; every full power loss becomes a restore from snapshot |

Ruled out: **iSCSI, NVMe-oF, NFS or RAM for `STATE`/`EPHEMERAL`** (Talos cannot do it today),
and **an external datastore or external etcd for a Talos-managed control plane** (Talos forbids
overriding where kube-apiserver finds etcd).

The rest of this file is the evidence.

## What Talos needs locally

### `STATE` is tied to the system disk, and the system disk is wherever `META` is

The volume config for `STATE` is hard-coded to provision on `system_disk` with a fixed size and no
selector override ([system_volumes.go], `manageStateConfigPresent`). The system disk controller
sets `system_disk` to the parent of whichever discovered partition is labelled `META`, and
destroys the resource if there is none ([system_disk.go]). `META` is written by the Talos
installer, so a node that has never been installed to a local disk has no system disk, and `STATE`
reports the phase `missing`.

The docs describe `STATE` as "the partition used for storing the system state, including machine
configuration" and say Talos "hardcodes the partition layout for the `EFI`, `META`, and `STATE`
partitions" ([Talos disk layout]).

What a missing `STATE` costs, from source:

- Config is not persisted. With `STATE` missing, config acquisition skips the disk and goes to
  the embedded/kernel-argument sources or maintenance mode ([acquire.go] `stateDisk`), and the
  persistence controller drops its work ([persistence.go]). A node would fetch its config from a
  `talos.config=` URL on every boot.
- Node identity has nowhere to live. `NodeIdentityController` mounts `STATE` to read or create
  `node-identity.yaml` ([node_identity.go]); the mounter waits for the mount status indefinitely
  ([volume_mount.go] `waitForMountStatus`). Discovery, KubeSpan and the generated iSCSI/NVMe
  initiator names consume that identity.

Nothing in the docs or source presents "no `STATE`" as a supported way to run a Kubernetes node.
It is the state a machine is in while booted from ISO or PXE before install. A Talos maintainer
put it as: Talos "can PXE boot easily, but it will require to be installed to disk once the
machine config is available" ([siderolabs/talos discussion #7852]).

### `EPHEMERAL` is always a partition on a matched disk

On metal, `EPHEMERAL` is built as `VolumeTypePartition`, XFS, provisioned in the system-disk wave
on a disk matched by `diskSelector`, defaulting to `system_disk` ([system_volumes.go]
`GetEphemeralVolumeTransformer`). A `VolumeConfig` document can move it to another disk or cap its
size ([Talos system volumes]), but it cannot change its type. If no disk matches the selector,
provisioning fails with "no disks matched selector for volume" ([locate.go]
`findCandidateDisks`).

The services that need it: CRI mounts `/var/lib`, `/var/lib/cni` and the `CRI` volume
([cri.go] `Volumes`), and etcd mounts `/var/lib` and the `ETCD` volume ([etcd.go] `Volumes`).

The Talos system requirements list a 10 GiB minimum system disk for both roles (100 GiB
recommended), and say installation creates `EFI`, `META`, `STATE` and `EPHEMERAL` automatically
([Talos system requirements]).

### etcd can have its own partition (v1.14+)

Since v1.14, `ETCD`, `CRI`, `KUBELET` and `LOG` can each be promoted from a directory under
`EPHEMERAL` to a dedicated partition, optionally on another disk via `diskSelector`. The choice is
fixed when the node is first provisioned, and switching later is rejected ([Talos v1.14.0 release
notes], "Dedicated System Volumes"; [Talos system volumes]). This is what makes option B possible:
etcd on a better device than the rest of `/var`.

## Network block storage (iSCSI, NVMe-oF): ruled out for system volumes

The kernel is not the obstacle. The Talos arm64 kernel builds in `CONFIG_ISCSI_TCP=y`,
`CONFIG_NVME_FABRICS=y` and `CONFIG_NVME_TCP=y` ([config-arm64]). The CM5 runs that kernel: the
Raspberry Pi overlay ships firmware, U-Boot and DTBs, not a kernel ([sbc-raspberrypi changelog]
"generate Pi 5 DTBs from a kernel matching the one Talos ships").

What is missing is a way to log in before `/var` exists:

- **iSCSI.** Talos has no machine-config field for an iSCSI session. The config schema mentions
  iSCSI only in a note about the in-tree volume plugin under workload isolation
  ([config.schema.json]). The initiator is the `iscsi-tools` system
  extension, whose `iscsid` service `depends` on `service: cri` and bind-mounts `/var/lib/iscsi`
  ([iscsid.yaml]). CRI needs `EPHEMERAL`, so an iSCSI LUN cannot hold `EPHEMERAL`, which would be a
  circular dependency. It cannot hold `STATE` either, which needs to be on the disk that carries
  `META`.
- **NVMe-oF.** The `nvme-cli` extension ships only the CLI ([nvme-cli manifest]), and Talos has no
  config for an NVMe-oF connection, so nothing issues the `connect` at boot. (Firmware-described
  NVMe-oF boot, the NBFT table, needs `CONFIG_NVME_NBFT`, which the arm64 config does not set.)
- **NBD.** `CONFIG_BLK_DEV_NBD=m` is built ([config-arm64]), but Talos ships no `nbd-client`.

Network block storage stays useful for **workload** persistent volumes through a CSI driver. That
is [#423](https://github.com/Syndic/unnatural_designs/issues/423)'s subject. Note that with v1.14
workload isolation enabled, the in-tree iSCSI volume plugin stops working and a CSI driver is
required ([Talos v1.14.0 release notes]).

## NFS: ruled out for system volumes and for etcd

- **Talos.** v1.15 adds NFS as an `ExternalVolumeConfig` filesystem type, mounted at
  `/var/mnt/<name>` ([Talos v1.15.0-rc.0 release notes], "NFS External Volumes"). These are user
  volumes. They sit under `/var`, so they cannot be `/var`, and the `ETCD` volume is only ever a
  directory or a partition ([system_volumes.go] `promotableVolumeDefinitions`). Talos does not
  netboot with an NFS root either. It boots a kernel and initramfs and then needs a disk, as above.
- **etcd.** The etcd docs do not mention NFS. Red Hat's etcd guidance for OpenShift/OKD says:
  "Avoid NAS or SAN setups and spinning drives" and "Avoid using the Network File System (NFS)
  protocol or other network based file systems" ([OKD recommended etcd practices]). etcd's storage
  engine, bbolt, takes an `flock` on its file and `mmap`s it ([bbolt bolt_unix.go]). Both
  semantics depend on the filesystem, and Talos's own NFS v3 default is `nolock`
  ([Talos v1.15.0-rc.0 release notes]).

## RAM: not available, and costly if it were

- **System volumes.** No tmpfs `STATE`/`EPHEMERAL` in any release. The maintainer's position:
  RAM-only netboot "depends on #10950 to skip installation and on (no ticket yet) support for
  provisioning volumes using `tmpfs` (EPHEMERAL/STATE)", and later "It won't happen in 1.12"
  ([siderolabs/talos#11317]). #10950 shipped as `UnattendedInstall` in v1.14 ([Talos v1.14.0
  release notes]). The tmpfs part is [#11446] (open, no milestone), with [PR #12631] still open
  and unmerged (titled as a draft, last updated 2026-11-27). v1.15.0-rc.0 adds tmpfs only as a
  **user** volume type, and says its content "is
  lost when the volume is unmounted (e.g. on reboot...)" ([Talos v1.15.0-rc.0 release notes],
  "tmpfs User Volumes").
- **RAM block devices.** The arm64 kernel builds `CONFIG_BLK_DEV_RAM=y` ([config-arm64]), so a
  `brd` RAM disk could be created from kernel arguments. However, Talos's disk discovery skips them
  explicitly ("ignore ram disks (/dev/ramX), major number is 1", [disks.go], [discovery.go]).
  `CONFIG_ZRAM` is not set.

**If tmpfs `EPHEMERAL` lands**, etcd in RAM behaves like this. When one control-plane node
reboots, it comes back with an empty data directory. Talos's join path then removes the existing
member with the same name and re-adds the node as a learner, then promotes it ([etcd
membership.go] `JoinAsLearner`; [controllers/etcd membership.go]: "The data of a voting member is
never wiped, unless the machine is requested to leave the cluster", and learner data is
disposable). Two consequences follow:

- While one member rejoins, the cluster runs on the other two, and losing a second member in that
  window loses quorum.
- Losing a majority at once, as in a whole-house power cut, loses the data outright. The cluster
  then has to be rebuilt with `talosctl bootstrap --recover-from=<snapshot>` ([Talos v1.14 CLI
  reference]; [Talos disaster recovery]). The snapshots would have to live somewhere else, such as
  the NAS, and anything written after the last snapshot is lost.

## etcd's storage requirements, and 1 GbE

From the etcd docs:

- "etcd is very sensitive to disk write latency." It needs "Typically 50 sequential IOPS (e.g., a
  7200 RPM disk)", and 500 for heavily loaded clusters. "When possible, back etcd's storage with a
  SSD" ([etcd hardware]).
- Thresholds for judging a disk: `wal_fsync_duration_seconds` "p99 duration should be less than
  10ms" and `backend_commit_duration_seconds` "p99 duration should be less than 25ms", with `fio`
  as the benchmarking tool ([etcd FAQ]). Red Hat's fio check passes at a p99 fsync under 20 ms
  ([OKD recommended etcd practices]).
- "disk latency is part of leader liveness": slow fsyncs make etcd miss heartbeats, which causes
  request timeouts and leader loss ([etcd FAQ]; [etcd tuning]). The defaults are a 100 ms heartbeat
  and a 1000 ms election timeout ([etcd tuning]).
- Network: "1GbE is sufficient for common etcd deployments", and 10 GbE mainly shortens recovery
  for large clusters ([etcd hardware]).

So 1 GbE bandwidth is not the constraint. Latency per fsync is. No published benchmark of etcd on
iSCSI or NFS over 1 GbE turned up, so the following is an estimate, not a measurement. A
~2.3 KB WAL write takes roughly 20 µs to serialize at 1 Gbit/s, and a LAN round trip is a
fraction of a millisecond. The rest of an fsync's cost is the NAS's sync-write path. On ZFS that is
the ZIL: on the data vdevs unless the pool has a separate low-latency SLOG device, which TrueNAS
describes as the way to stop sync writes being bound by pool IOPS ([TrueNAS ZIL and SLOG]). On a
pool of spinning disks without a SLOG, a p99 under 10 ms is not something to assume. This matters
for option D, where etcd's disk is a zvol on that pool.

Whatever device is chosen, the deciding test is the one etcd names: `fio` with
`--fdatasync=1` at about the WAL record size, run on that device, and read the p99 ([etcd FAQ]).
That applies to the microSD card (A, B workers), the USB SSD (B, C), and a zvol on the NAS (D).

## Alternatives for etcd itself

- **External etcd, or kine/SQL in place of etcd: not possible with a Talos control plane.** Talos
  always points kube-apiserver at `https://127.0.0.1:2379`, and lists `etcd-servers` (and the
  etcd client cert flags) as `MergeDenied`, so `extraArgs` cannot override them
  ([control_plane.go]; [control_plane_final.go]). The only external-datastore route is a control
  plane not managed by Talos (for example a hosted control plane such as Kamaji), with Talos
  workers joining it. That route was not investigated here and moves the control plane off the
  CM5s anyway.
- **Control plane on the NAS (option D).** TrueNAS SCALE 25.10 runs VMs whose disks are zvols
  ([TrueNAS 25.10 virtual machines]). Talos control-plane VMs there would have an ordinary local
  disk from Talos's point of view, so the above restrictions stop applying. The costs: the CM5s
  become workers only; the NAS's CPU and RAM carry two clusters' control planes; and the NAS, an
  accepted single point of failure for storage, also becomes the control plane's. The VMs would
  be amd64 and the workers arm64, so every control-plane-scheduled image must be multi-arch, or
  the control-plane nodes must stay unschedulable.
- **etcd in RAM and rebuilt from snapshots.** See the RAM section: not available today, and
  costly when it is.

## Bearing on the map

- The map's premise that nodes are diskless and keep their state on the NAS cannot be met with
  Talos for `STATE`/`EPHEMERAL` today.
  [#428](https://github.com/Syndic/unnatural_designs/issues/428) has to choose among A–D (or
  accept E's wait). The CM5-PoE-BASE-A has a microSD slot and two USB 3.2 Gen 1 ports
  ([Waveshare CM5-PoE-BASE-A wiki]), so A–C need no M.2 drive.
- A local install also creates `EFI`/`META` on that device, which interacts with how the node
  boots ([#421](https://github.com/Syndic/unnatural_designs/issues/421),
  [#427](https://github.com/Syndic/unnatural_designs/issues/427)).
- Only control-plane nodes run etcd: 3 per cluster, 6 of the 9. Workers need `EPHEMERAL` but
  have no etcd latency requirement. This is why option B is cheaper than C.

[siderolabs/talos#11317]: https://github.com/siderolabs/talos/issues/11317
[#11446]: https://github.com/siderolabs/talos/issues/11446
[PR #12631]: https://github.com/siderolabs/talos/pull/12631
[siderolabs/talos discussion #7852]: https://github.com/siderolabs/talos/discussions/7852
[system_volumes.go]: https://github.com/siderolabs/talos/blob/v1.15.0-rc.0/internal/app/machined/pkg/controllers/block/internal/volumes/volumeconfig/system_volumes.go
[system_disk.go]: https://github.com/siderolabs/talos/blob/v1.15.0-rc.0/internal/app/machined/pkg/controllers/block/system_disk.go
[locate.go]: https://github.com/siderolabs/talos/blob/v1.15.0-rc.0/internal/app/machined/pkg/controllers/block/internal/volumes/locate.go
[disks.go]: https://github.com/siderolabs/talos/blob/v1.15.0-rc.0/internal/app/machined/pkg/controllers/block/disks.go
[discovery.go]: https://github.com/siderolabs/talos/blob/v1.15.0-rc.0/internal/app/machined/pkg/controllers/block/discovery.go
[acquire.go]: https://github.com/siderolabs/talos/blob/v1.15.0-rc.0/internal/app/machined/pkg/controllers/config/acquire.go
[persistence.go]: https://github.com/siderolabs/talos/blob/v1.15.0-rc.0/internal/app/machined/pkg/controllers/config/persistence.go
[node_identity.go]: https://github.com/siderolabs/talos/blob/v1.15.0-rc.0/internal/app/machined/pkg/controllers/cluster/node_identity.go
[volume_mount.go]: https://github.com/siderolabs/talos/blob/v1.15.0-rc.0/internal/app/machined/pkg/automaton/blockautomaton/volume_mount.go
[cri.go]: https://github.com/siderolabs/talos/blob/v1.15.0-rc.0/internal/app/machined/pkg/system/services/cri.go
[etcd.go]: https://github.com/siderolabs/talos/blob/v1.15.0-rc.0/internal/app/machined/pkg/system/services/etcd.go
[etcd membership.go]: https://github.com/siderolabs/talos/blob/v1.15.0-rc.0/internal/pkg/etcd/membership.go
[controllers/etcd membership.go]: https://github.com/siderolabs/talos/blob/v1.15.0-rc.0/internal/app/machined/pkg/controllers/etcd/membership.go
[control_plane.go]: https://github.com/siderolabs/talos/blob/v1.15.0-rc.0/internal/app/machined/pkg/controllers/k8s/control_plane.go
[control_plane_final.go]: https://github.com/siderolabs/talos/blob/v1.15.0-rc.0/internal/app/machined/pkg/controllers/k8s/control_plane_final.go
[config.schema.json]: https://github.com/siderolabs/talos/blob/v1.15.0-rc.0/website/content/v1.15/schemas/config.schema.json
[Talos v1.14.0 release notes]: https://github.com/siderolabs/talos/releases/tag/v1.14.0
[Talos v1.15.0-rc.0 release notes]: https://github.com/siderolabs/talos/releases/tag/v1.15.0-rc.0
[Talos system volumes]: https://docs.siderolabs.com/talos/v1.14/configure-your-talos-cluster/storage-and-disk-management/disk-management/system
[Talos disk layout]: https://docs.siderolabs.com/talos/v1.14/configure-your-talos-cluster/storage-and-disk-management/disk-management/layout
[Talos system requirements]: https://docs.siderolabs.com/talos/v1.14/getting-started/system-requirements
[Talos v1.14 CLI reference]: https://docs.siderolabs.com/talos/v1.14/reference/cli
[Talos disaster recovery]: https://docs.siderolabs.com/talos/v1.13/build-and-extend-talos/cluster-operations-and-maintenance/disaster-recovery
[config-arm64]: https://github.com/siderolabs/pkgs/blob/main/kernel/build/config-arm64
[sbc-raspberrypi changelog]: https://github.com/siderolabs/sbc-raspberrypi/blob/main/CHANGELOG.md
[iscsid.yaml]: https://github.com/siderolabs/extensions/blob/main/storage/iscsi-tools/iscsid.yaml
[nvme-cli manifest]: https://github.com/siderolabs/extensions/blob/main/tools/nvme-cli/manifest.yaml.tmpl
[bbolt bolt_unix.go]: https://github.com/etcd-io/bbolt/blob/main/bolt_unix.go
[etcd hardware]: https://etcd.io/docs/v3.6/op-guide/hardware/
[etcd FAQ]: https://etcd.io/docs/v3.6/faq/
[etcd tuning]: https://etcd.io/docs/v3.6/tuning/
[OKD recommended etcd practices]: https://docs.okd.io/4.9/scalability_and_performance/recommended-host-practices.html
[TrueNAS ZIL and SLOG]: https://www.truenas.com/docs/references/zil-and-slog/
[TrueNAS 25.10 virtual machines]: https://www.truenas.com/docs/scale/25.10/scaletutorials/virtualmachines/
[Waveshare CM5-PoE-BASE-A wiki]: https://www.waveshare.com/wiki/CM5_PoE_BASE_A
