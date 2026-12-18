# What the NAS can serve for network boot and persistent volumes

Research for [#423](https://github.com/Syndic/unnatural_designs/issues/423). Sources checked
2026-12-18, against TrueNAS 25.10.9, truenas-csi v1.4.0, democratic-csi v1.9.5 and Talos v1.14.8.
Bracketed numbers point at [Sources](#sources).

## Answer

- **Boot.** 25.10 has no built-in TFTP or HTTP service. Both come from apps: the catalog's
  *TFTP Server* (tftpd-hpa) and *Netboot.xyz* apps, or a Custom App for a plain HTTP server. NFS
  shares, iSCSI targets and NVMe-oF/TCP subsystems are all built in and can back a node's volumes;
  whether Talos can use them for root or system state is #421/#422's question, not the NAS's.
- **Persistent volumes.** Two maintained CSI drivers support 25.10 and publish arm64 images:
  - **truenas-csi**, TrueNAS's own: NFS, iSCSI and NVMe-oF/TCP over the WebSocket API. It needs
    25.10.0 or later, and its node DaemonSet needs a patch to start on Talos.
  - **democratic-csi**: NFS, iSCSI, SMB and NVMe-oF. Its v1.9.5 release still uses the deprecated
    REST API. Its WebSocket rewrite supports TrueNAS 27 and later only.
- **Both authenticate with an API key**, which 25.10 ties to an administrative user and revokes if
  it is ever sent over plain HTTP, so both must reach the NAS over HTTPS.
- **Version floor.** Run 25.10.9 or later: 25.10.8 fixes NVMe/TCP data loss on large transfers,
  and 25.10.9 fixes an NFSv4.1/4.2 server heap overflow.

## Boot

### No built-in TFTP or HTTP service

The 25.10 Services screen lists FTP, iSCSI, NFS, SMB, SNMP, SSH and UPS [1]. NVMe-oF is set up
under Shares and its global screen is reachable from Services [2]. None of them is TFTP or a
general HTTP server.

### TFTP and HTTP from apps

Apps are Docker containers managed by TrueNAS; they need an apps pool chosen on the NAS. Both
catalog apps below are in the `community` train of `truenas/apps`, need SCALE 24.10.2.2 or later,
and run their container as root [3][4].

| App | Serves | Ports (defaults) | Storage | Network |
|---|---|---|---|---|
| TFTP Server (`tftpd-hpa`) [3] | TFTP | container 69, published on host 30031 | `tftpboot` dataset or host path, plus extra mounts | published port, or host networking |
| Netboot.xyz [4] | TFTP, plus nginx for boot assets | TFTP 31009, web UI 31010, assets port (`NGINX_PORT`) | `config` and assets datasets or host paths | published ports, or host networking |

- **Port 69.** TFTP clients that take the server from DHCP use UDP port 69 [11]. So either enable
  the app's host networking option, which binds 69 on every NAS interface (both cluster VLANs), or
  publish host port 69 in place of the default. Both apps allow any port from 1 to 65535 [3][4].
- **HTTP.** A plain static HTTP server (for kernel, initramfs or machine-config files) is a
  *Custom App*: a Docker Compose YAML deployed from the Apps screen [5]. Netboot.xyz's nginx port
  also serves files, but it is built around netboot.xyz's own menus.
- The Raspberry Pi bootloader can also boot over HTTP (boot mode `7`), but only signed images, and
  a custom host needs its public key written into the EEPROM [12]. Which boot path the CM5 uses is
  #421's question. Either way, the NAS side is one of the apps above.

**Needs configuring on the NAS:** an apps pool, the app, a dataset for the files, and port 69 or
the HTTP port reachable from the node VLANs. DHCP options pointing nodes at the NAS are on the UniFi
side (#424).

### Volumes for a node's root or system state

All three block and file protocols are built in [1][2]:

- **NFS** shares of datasets.
- **iSCSI** targets with zvol or file extents.
- **NVMe-oF/TCP** subsystems. Each subsystem has exactly one namespace (a new zvol, an existing
  file or a new file). Hosts can be limited by NQN, with optional DH-CHAP. TCP port 4420 is the
  default, and RDMA needs an Enterprise license [2].

The Talos kernel can mount all three. Its arm64 config sets `CONFIG_ROOT_NFS=y`,
`CONFIG_ISCSI_TCP=y` and `CONFIG_NVME_TCP=y` [13]. The Raspberry Pi 5 overlay ships firmware,
U-Boot and device trees, not its own kernel [14]. Whether Talos puts its root or `EPHEMERAL` state
on any of them is for #421 and #422.

## Persistent volumes

| | truenas-csi [6] | democratic-csi [8] |
|---|---|---|
| Maintainer | TrueNAS, "an official TrueNAS product" [7] | Community; latest release v1.9.5, 2026-01-07 [9] |
| TrueNAS versions | 25.10.0+ (refuses to start below API `v25.10.0`) [6] | v1.9.5 lists SCALE 25.10 support [9]; `next` is 27+ only [10] |
| Protocols | NFS, iSCSI, NVMe-oF/TCP | NFS, iSCSI, SMB, NVMe-oF |
| API | JSON-RPC 2.0 over WebSocket (`wss://…/api/current`) | REST `/api/v2.0` in v1.9.5 |
| Auth | API key (`auth.login_with_api_key`) | API key (Bearer) or username/password; SSH drivers also need SSH |
| arm64 | yes: `ghcr.io/truenas/truenas-csi:v1.4.0` index has `linux/arm64` | yes: `democraticcsi/democratic-csi:v1.9.5` has `linux/arm64` |
| Talos | node DaemonSet needs a patch (below) | documented in the README (below) |

### truenas-csi

- **Protocols.** It provisions NFS shares (RWX), iSCSI zvols, and NVMe-oF/TCP zvols with optional
  DH-CHAP. It supports expansion, snapshots and clones, ZFS compression and encryption, and
  scheduled snapshots [6].
- **API and auth.** It speaks only the WebSocket API. It checks for API version `v25.10.0` and
  refuses older servers. It logs in with an API key via `auth.login_with_api_key` [6]. An open
  issue reports that method deprecated in TrueNAS 26 in favour of `auth.login_ex` [15b]. That
  matters at the next NAS major upgrade, not on 25.10.
- **Needs configuring on the NAS:**
  - an API key for an administrative user
  - HTTPS on the web interface
  - a pool, and optionally a parent dataset per StorageClass (`datasetPath`)
  - the NFS, iSCSI or NVMe-oF service, for each protocol in use
  - **an iSCSI portal created by hand.** The driver fails with "no iSCSI portal listens on …" if
    none listens on the configured address or `0.0.0.0` [16].

  The driver creates the NVMe-oF port itself if it is missing [16]. It also creates and deletes
  each volume's target, extent, initiator and auth group, NFS share, or subsystem.
- **On Talos:**
  - The node DaemonSet mounts host `/etc/iscsi` as a `hostPath` of type `Directory`, which Talos
    does not have. So the node pods never start [15a]. This happens even for NFS-only or
    NVMe-oF-only installs, because the iSCSI mounts are unconditional and no chart value turns
    them off [15c]. The workaround in that thread is to patch the volume to `DirectoryOrCreate`
    (Kustomize or a Helm post-render). A PR making that change is open [15d].
  - The earlier failure with `iscsiadm` at Talos's `/usr/local/sbin` path is fixed (closed
    2026-08-24) [15e].
- **Open issues to know about:**
  - NVMe/TCP buffered writes over 4 MiB were silently lost [15f]. TrueNAS fixed the target side in
    25.10.8 (NAS-144298) [1].
  - The controller and node plugins cannot start while TrueNAS is unreachable, which blocks iSCSI
    unstage [15g].

### democratic-csi

- **Drivers for TrueNAS** [8]:
  - `freenas-nfs`, `freenas-iscsi`, `freenas-smb` and `freenas-nvmeof` use SSH plus the API.
  - `freenas-api-nfs`, `freenas-api-iscsi`, `freenas-api-smb` and `freenas-api-nvmeof` use the API
    only. The README marks them "EXPERIMENTAL" and SCALE-only, and notes a 1 GiB minimum volume
    size.

  v1.9.5 added both NVMe-oF drivers "to use the new nvmeof features of TrueNAS 25.10+" and limits
  images to amd64 and arm64 [9]. Its CI runs csi-sanity against SCALE 25.10 with the four
  `freenas-api-*` drivers [17].
- **The API problem.** v1.9.5's HTTP client calls the REST API at `/api/v2.0` [18]. That works on
  25.10, but REST is deprecated, 25.10.1+ raises a daily alert when it is used, and TrueNAS 27
  removes it [1]. The maintainer's `next` images are a WebSocket rewrite. They support TrueNAS 27
  and later only and drop every earlier version, because 25.10's WebSocket API "lacks some newer
  features" the rewrite uses [10]. So on 25.10 you run v1.9.5 over REST, and you must change
  driver versions at the same time as the NAS upgrade to 27. The tracking issue has been open
  since 2025-08 with no release yet [10].
- **Auth.** Use either an `apiKey` (sent as `Bearer`) or a username and password [18]. With an API
  key, the scheme must be `https` on port 443. Over plain HTTP the driver refuses to send it,
  since TrueNAS would revoke it [10][19]. The SSH-based drivers also need the SSH service and a
  user with passwordless `sudo` (or root) [8].
- **Needs configuring on the NAS** [8]:
  - an API key and HTTPS
  - a parent dataset (`datasetParentName`) and a separate snapshot parent
  - the services for each protocol
  - for iSCSI, a portal and an initiator group created by hand, with their IDs in the driver
    config
  - for NVMe-oF, at least one port (TCP 4420), which the driver does not manage
- **On Talos.** The README documents iSCSI [8]:
  - the `iscsi-tools` extension
  - `node.hostPID: true`
  - `ISCSIADM_HOST_STRATEGY=nsenter` and `ISCSIADM_HOST_PATH=/usr/local/sbin/iscsiadm`
  - `iscsiDirHostPath: /var/iscsi`
  - a namespace labelled `pod-security.kubernetes.io/enforce=privileged`

### Talos node prerequisites (either driver)

- **NFS**: the NFS client ships in the Talos-maintained `kubelet` image. No extension is needed
  [20].
- **iSCSI**: needs the `iscsi-tools` system extension [20].
- **NVMe/TCP**: `nvme_tcp` is built into the Talos kernel [20][13].

### Two clusters on one NAS

Both drivers keep clusters apart by dataset:

- **democratic-csi**: one install per cluster, each with its own `datasetParentName`,
  `instance_id` and name prefix or suffix [8].
- **truenas-csi**: a `datasetPath` per StorageClass [6].

An API key belongs to one user [19], so separate service users per cluster let either cluster's
access be revoked alone.

## 25.10 changes that affect boot or storage

- **REST API** [1]:
  - deprecated in 25.04
  - every remaining job and event migrated to the JSON-RPC 2.0 WebSocket API in 25.10
  - daily usage alerts since 25.10.1
  - removed in TrueNAS 27
- **API keys are user-linked and password-equivalent** [19]:
  - HTTPS is required.
  - A key used over HTTP is revoked automatically.
  - Keys created through the API with a method allow list are revoked on upgrade.
  - Access is scoped by the key's user, not by a per-key method list; the docs say to create a
    service account with the rights it needs.
- **NVMe-oF is new in 25.10** [1][2]:
  - TCP in the Community Edition, RDMA in Enterprise
  - default port 4420
  - it does not work with VMware ESXi, which does not affect us
- **The built-in Certificate Authority is removed** [1]. For an API certificate the drivers can
  verify, either import a certificate signed elsewhere, or keep the self-signed one and use the
  drivers' skip-verify options. truenas-csi also accepts a private CA [6].
- **Maintenance releases** [1]:
  - 25.10.8 (2026-11-05) fixes the NVMe/TCP over-4-MiB transfer failure.
  - 25.10.9 (2026-12-15) fixes CVE-2026-99362 ("NFS2ROOT"), a heap overflow in the NFSv4.1/4.2
    server.
- **Apps** stay Docker-based. Containers change backend in TrueNAS 27. Neither change
  touches the boot apps above [1].

## Sources

1. TrueNAS 25.10 (Goldeye) Version Notes, including the 25.10.1–25.10.9 notable changes,
   "Upgrading TrueNAS" (API), "Containers and Virtual Machines" and "TrueNAS Apps".
   <https://www.truenas.com/docs/scale/25.10/gettingstarted/versionnotes/>
2. TrueNAS 25.10, NVMe-oF tutorials.
   <https://www.truenas.com/docs/scale/25.10/scaletutorials/shares/nvme-of/> and
   <https://www.truenas.com/docs/scale/25.10/scaletutorials/shares/nvme-of/managing-nvme-of-subsystems/>
3. `truenas/apps`, `ix-dev/community/tftpd-hpa` (`app.yaml`, `questions.yaml`, `ix_values.yaml`).
   <https://github.com/truenas/apps/tree/master/ix-dev/community/tftpd-hpa>, catalog page
   <https://apps.truenas.com/catalog/tftpd-hpa/>
4. `truenas/apps`, `ix-dev/community/netbootxyz`.
   <https://github.com/truenas/apps/tree/master/ix-dev/community/netbootxyz>, catalog page
   <https://apps.truenas.com/catalog/netbootxyz/>
5. TrueNAS Apps Market, Installing Custom Apps.
   <https://apps.truenas.com/managing-apps/installing-custom-apps/>
6. `truenas/truenas-csi` README (v1.4.0, 2026-10-05) and `pkg/client/apiversion.go`
   (`MinAPIVersion = "v25.10.0"`), `pkg/client/client.go`. <https://github.com/truenas/truenas-csi>
7. TrueNAS docs, CSI Driver. <https://www.truenas.com/docs/solutions/integrations/csi-driver/>
8. `democratic-csi/democratic-csi` README and `examples/freenas-api-*.yaml`.
   <https://github.com/democratic-csi/democratic-csi>
9. democratic-csi `CHANGELOG.md`, v1.9.5.
   <https://github.com/democratic-csi/democratic-csi/blob/master/CHANGELOG.md>
10. democratic-csi #509 (REST deprecation; maintainer comment on `next`) and #574 (API key over
    clear text). <https://github.com/democratic-csi/democratic-csi/issues/509>,
    <https://github.com/democratic-csi/democratic-csi/issues/574>
11. RFC 1350, The TFTP Protocol (Revision 2). <https://www.rfc-editor.org/rfc/rfc1350>
12. Raspberry Pi documentation, HTTP boot.
    <https://github.com/raspberrypi/documentation/blob/master/documentation/asciidoc/computers/raspberry-pi/boot-http.adoc>
13. `siderolabs/pkgs`, `kernel/build/config-arm64`.
    <https://github.com/siderolabs/pkgs/blob/main/kernel/build/config-arm64>
14. `siderolabs/sbc-raspberrypi` (`Pkgfile`, `profiles/rpi_5`, `artifacts/`).
    <https://github.com/siderolabs/sbc-raspberrypi>
15. truenas-csi issues: (a) [#80](https://github.com/truenas/truenas-csi/issues/80),
    (b) [#92](https://github.com/truenas/truenas-csi/issues/92),
    (c) [#84](https://github.com/truenas/truenas-csi/issues/84),
    (d) [#93](https://github.com/truenas/truenas-csi/pull/93),
    (e) [#56](https://github.com/truenas/truenas-csi/issues/56),
    (f) [#82](https://github.com/truenas/truenas-csi/issues/82),
    (g) [#97](https://github.com/truenas/truenas-csi/issues/97)
16. truenas-csi `pkg/driver/driver.go` (`ISCSIPortalID`, `resolveOrCreateNVMePort`).
    <https://github.com/truenas/truenas-csi/blob/master/pkg/driver/driver.go>
17. democratic-csi `.github/workflows/main.yml` (`csi-sanity-truenas-scale-25_10`) and
    `ci/configs/truenas/scale/25.10/`.
    <https://github.com/democratic-csi/democratic-csi/tree/master/ci/configs/truenas/scale/25.10>
18. democratic-csi `src/driver/freenas/http/index.js`.
    <https://github.com/democratic-csi/democratic-csi/blob/master/src/driver/freenas/http/index.js>
19. TrueNAS 25.10, Managing API Keys.
    <https://www.truenas.com/docs/scale/25.10/scaletutorials/toptoolbar/managingapikeys/>
20. Sidero Labs, Talos storage guide. <https://docs.siderolabs.com/kubernetes-guides/csi/storage>
