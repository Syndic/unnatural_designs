# CNIs under Istio ambient mode on Talos Linux (arm64)

Research for [#425](https://github.com/Syndic/unnatural_designs/issues/425), feeding the decision
in [#432](https://github.com/Syndic/unnatural_designs/issues/432). Gathered 2026-12-18 against
Istio 1.32.2, Talos Linux 1.14 (kernel 7.3.9 arm64), Cilium 1.20 and Calico 3.33 docs. Each claim
links its source; claims marked **(inference)** are reasoned from sources rather than stated by
one.

## Answer

Istio ambient mode does not pick a CNI: `istio-cni` chains after whatever primary CNI is installed
and sets up redirection inside each pod's network namespace [I1][I2]. Istio documents special
configuration for one CNI only, Cilium [I3]. Neither Istio nor Talos documents a Talos-specific
Istio procedure (see "Talos" below), so the Talos work is the generic Talos requirements applied to
Istio's components.

| Combination | Viable | LoadBalancer IPs from | Key caveats |
| --- | --- | --- | --- |
| Flannel (Talos default) + kube-proxy | Yes | MetalLB (L2 or BGP) | No LB of its own; network policy only via Talos's `kubeNetworkPoliciesEnabled` |
| Cilium + kube-proxy | Yes | Cilium BGP, or MetalLB | `cni.exclusive=false`; no `bpf.masquerade`; no Cilium L7 policy on mesh pods; no Cilium L2 announcements (needs kube-proxy replacement) |
| Cilium, kube-proxy replacement | Yes | Cilium L2 announcements or BGP | All of the above, plus `socketLB.hostNamespaceOnly=true` |
| Calico (nftables or eBPF) + upstream Istio | Yes, less documented | Calico BGP, or MetalLB | Tested by Istio in 2024 but no Istio config section; eBPF connect-time LB is incompatible with ambient in Calico's own integration; no L2 in Calico Open Source |
| Calico's bundled Istio (Tigera operator) | Tech preview | as above | Calico ships its own Istio 1.29 and modified ztunnel; not upstream Istio |
| kube-router, others | Undocumented | kube-router BGP, or MetalLB | No Istio or Talos guidance found |

All Istio ambient components (`ztunnel`, `install-cni`, `proxyv2` for waypoints, `pilot`) publish
`linux/arm64` images [A1], and Talos's arm64 kernel has every netfilter feature ambient's in-pod
rules use built in rather than as modules [T6].

## Istio ambient's CNI model

- `istio-cni` installs a chained CNI plugin that the container runtime runs after the primary
  CNI plugin; the node agent then enters the pod's network namespace and installs rules
  redirecting to ztunnel on ports 15001, 15006 and 15008 [I2]. Istio states that this lets ambient
  work alongside any Kubernetes CNI plugin [I2], and that the CNI agent is compatible with any CNI
  that follows the CNI spec [I1].
- The in-pod redirection design (Istio 1.21+) was tested on GKE, AKS and EKS with every CNI they
  offer, and with Calico and Cilium [I4].
- The platform prerequisites page lists only Cilium under CNI-specific configuration; Calico and
  Flannel have no section (Flannel appears only as k3d's default CNI, and k3d is a listed platform)
  [I3].
- The CNI chart's defaults are `cniConfDir: /etc/cni/net.d`, `cniBinDir: /opt/cni/bin` [S1].
- Native nftables rules for ambient are available since Istio 1.28 via
  `values.global.nativeNftables=true` [I6]; the default (`nativeNftables: false`) uses iptables
  [S1].
- Kubelet health probes reach ambient pods SNATed from the link-local address `169.254.7.127`, so a
  default-deny policy that does not allow that source breaks probes [I3]. Istio documents this for
  Cilium; it applies equally to any CNI enforcing default-deny **(inference)**.
- Network policies need to allow the HBONE port 15008 between mesh workloads [C3].

## Talos

**No Talos-specific Istio documentation exists in either project.** Istio's ambient platform
prerequisites cover GKE, EKS, k3d, K3s, MicroK8s, minikube and OpenShift [I3]; its platform setup
index has no Talos entry [I5]; `manifests/helm-profiles` has no `platform-talos` profile [S2]. The
Sidero docs index has no Istio page [T1]. Talos appears in Istio only as a 1.15 change (the CNI
no longer needs the host's `nsenter` binary, naming Talos as an example of a minimal host OS) [I7]
and as a CA-bundle path in Istio's source [S3]. A 2023 Talos issue asking for ambient support
closed stale; a Talos maintainer there stated that Talos does not block iptables changes but
does not let Kubernetes workloads load kernel modules [T7].

What Talos does require, applied to Istio:

1. **Pod Security Admission.** Talos enforces `baseline` on every namespace except `kube-system`
   [T2]. `istio-cni-node` needs `privileged` because it uses `hostPath` volumes [I8]; ztunnel adds
   `NET_ADMIN`, `SYS_ADMIN` and `NET_RAW` and mounts a `hostPath` [S4], which `baseline` also
   rejects **(inference from the PSS definitions)**. So label `istio-system` with
   `pod-security.kubernetes.io/enforce=privileged`, as Istio's PSA guide does for the CNI [I8], or
   install both DaemonSets into `kube-system`.
2. **Replacing Flannel.** For any CNI other than Flannel, Talos 1.14+ deletes the
   `KubeFlannelCNIConfig` document (before 1.14: `cluster.network.cni.name: none`); kube-proxy is
   disabled with `KubeProxyConfig` `enabled: false` (before 1.14: `cluster.proxy.disabled: true`)
   [T3][T4].
3. **CNI paths.** Talos's Flannel writes its conflist to `/etc/cni/net.d` [S5], matching Istio's
   default `cniConfDir` [S1]; Talos's Cilium guide sets no CNI path overrides [T3]. So no
   `cniConfDir`/`cniBinDir` override is expected, unlike K3s **(inference)**.
4. **Kernel.** Talos workloads cannot load kernel modules [T3][T7]. The arm64 kernel has
   TPROXY, the socket match, mark/connmark, `REDIRECT`, NAT, `ip_set` and nftables `tproxy`/`socket`
   built in (`=y`) [T6], so nothing ambient's rules use needs loading. The same config leaves
   `CONFIG_NETFILTER_XTABLES_LEGACY` unset [T6], so only the nft-backed iptables works on Talos;
   istio-cni picks its iptables binary by detecting which backend already holds rules in the host
   netns [S6], and Talos runs kube-proxy in `nftables` mode by default and recommends no other
   value [T5]. Whether the detection always lands on `iptables-nft` there is untested;
   `global.nativeNftables=true` sidesteps the question **(inference)**. Istio documents nothing
   about kube-proxy modes for ambient.

## arm64

- Istio has built arm64 images since 1.15, naming the Raspberry Pi as a target [I9]. The 1.32.2
  image indexes for `ztunnel`, `install-cni`, `proxyv2` and `pilot` each list `linux/arm64`
  [A1]. Waypoints are `proxyv2` Envoy deployments, so they are covered by that image.
- Istio 1.31.6 and 1.32.2 fixed ztunnel failing with `Unsupported system page size` on arm64
  kernels with 16K or 64K pages, naming the Raspberry Pi 5 as an example [I10][I11]. Talos's
  arm64 kernel uses 4K pages (`CONFIG_ARM64_4K_PAGES=y`) [T6], so it was not affected either way.
- Cilium 1.20.6 and Calico 3.31.4 images list `linux/arm64` [A1]. Flannel is the CNI Talos
  deploys itself [T4], and Talos supports arm64 [T9].
- Talos ships an `rpi_5` overlay [T8], which carries firmware, DTBs and U-Boot rather than a kernel
  [T8], so the stock arm64 kernel config above is the one CM5 nodes boot **(inference from the
  overlay's layout)**. The Talos 1.14 support matrix lists Raspberry Pi 4B and CM4 but not the Pi
  5 or CM5 [T9]; that is a separate question from the CNI.

## LoadBalancer IP announcement

Nothing in Istio's docs says LoadBalancer announcement conflicts with ambient. The conflicts that
exist come from the datapath features the announcement mode requires.

- **Cilium L2 announcements** require kube-proxy replacement to be enabled [C1]. Under kube-proxy
  replacement, Cilium's Istio page requires `socketLB.hostNamespaceOnly=true` so in-pod socket
  load balancing does not bypass Istio's redirection [C2]; Istio's own page defers to Cilium's
  docs for these options [I3]. L2 announcements are beta, put all traffic for an IP on one node,
  are incompatible with `externalTrafficPolicy: Local`, and need `k8sClientRateLimit` raised
  [C1].
- **Cilium BGP Control Plane** does not require kube-proxy replacement [T10]. Talos documents
  peering it through Talos's native BGP [T10]. LB IPAM allocates the addresses and stays
  dormant until a pool exists; it announces nothing by itself [C4].
- **Calico Open Source** advertises `status.loadBalancer.ingress` IPs over BGP only, and can
  allocate them from an IPPool with `allowedUses: LoadBalancer` [C5]. L2 reachability without BGP
  is documented for Calico Cloud, not Calico Open Source [C6]. Talos's Calico guide installs with
  `bgp: Disabled` [T11], which would have to change.
- **MetalLB** lists Flannel and Cilium as compatible, and Calico and kube-router as mostly
  compatible with known issues [M1]; Talos documents
  MetalLB BGP through its native BGP [T12]. It is independent of the CNI choice, so it is the
  L2 option for Flannel or Calico.

BGP in either form needs a peer on the network side; whether the UniFi gateway offers one is a
network question outside this ticket.

## Per-CNI detail

### Cilium

Required with ambient [I3][C2]:

- `cni.exclusive=false`, or Cilium deletes istio-cni's chained config.
- Keep `bpf.masquerade` off; enabling it is unsupported with ambient and breaks probes.
- With default-deny policies, a `CiliumClusterwideNetworkPolicy` allowing `169.254.7.127/32`.
- With `kubeProxyReplacement=true`: `socketLB.hostNamespaceOnly=true`.

Cilium recommends running with kube-proxy (`kubeProxyReplacement: false`) for Istio, and supports
full replacement with the setting above [C2]. Cilium L7 HTTP policy on ambient workloads breaks
traffic, because Cilium's HTTP proxy interferes with Istio's mTLS connections; L4 policy works,
and Cilium sees mesh traffic only as port-15008 tunnels [C2].

Talos's Cilium values on top: `ipam.mode=kubernetes`, `cgroup.autoMount.enabled=false`,
`cgroup.hostRoot=/sys/fs/cgroup`, capability lists without `SYS_MODULE`, and without kube-proxy
`k8sServiceHost=localhost`, `k8sServicePort=7445` (KubePrism) [T3]. Talos's guide does not mention
`cni.exclusive` or Istio [T3], so those values must be added.

### Calico

Upstream Istio on Calico has no Istio configuration section [I3] but was in Istio's 2024 test set
[I4]. Talos documents Calico in nftables and eBPF dataplanes [T11]. Calico's own ambient
integration is a tech preview that ships a bundled Istio 1.29.10 with a modified ztunnel, installed
via the Tigera operator's `Istio` resource; it states that connect-time load balancing and
application-layer policy are incompatible with ambient mode, and that the modified ztunnel
behaviour is lost with waypoints [C3][C7]. Connect-time load balancing is the
mechanism Cilium's `socketLB.hostNamespaceOnly` restricts, so Calico's eBPF dataplane would likely
need the equivalent restriction with upstream Istio too **(inference)**.

### Flannel

Talos's default, with kube-proxy handling Services and, since Talos 1.13, optional network policy
via `kubeNetworkPoliciesEnabled` [T4]. No Istio configuration is documented or expected beyond the
Talos items above. It has no LoadBalancer feature, so LoadBalancer IPs need MetalLB [M1].

## SPIFFE

Ambient's identities come from Istio, not the CNI, so the CNI choice does not constrain SPIFFE.
Running Cilium's or Calico's L7 or mesh features alongside Istio's mTLS is what the sources warn
against [C2][C3].

## Sources

- [I1] Istio, *Install the Istio CNI node agent*:
  <https://istio.io/latest/docs/setup/additional-setup/cni/>
- [I2] Istio, *Ztunnel traffic redirection*:
  <https://istio.io/latest/docs/ambient/architecture/traffic-redirection/>
- [I3] Istio 1.32, *Platform-Specific Prerequisites* (ambient):
  <https://istio.io/latest/docs/ambient/install/platform-prerequisites/>
- [I4] Istio blog, *Maturing Istio Ambient: Compatibility Across Various Kubernetes Providers and
  CNIs* (2024-01-29): <https://istio.io/latest/blog/2024/inpod-traffic-redirection-ambient/>
- [I5] Istio, *Platform Setup*: <https://istio.io/latest/docs/setup/platform-setup/>
- [I6] Istio 1.28 release announcement, "Native nftables Support in Ambient Mode":
  <https://istio.io/latest/news/releases/1.28.x/announcing-1.28/>
- [I7] Istio 1.15 change notes:
  <https://istio.io/latest/news/releases/1.15.x/announcing-1.15/change-notes/>
- [I8] Istio, *Pod Security Admission*:
  <https://istio.io/latest/docs/setup/additional-setup/pod-security-admission/>
- [I9] Istio 1.15 announcement, "arm64 support":
  <https://istio.io/latest/news/releases/1.15.x/announcing-1.15/>
- [I10] Istio 1.32.2 release notes:
  <https://istio.io/latest/news/releases/1.32.x/announcing-1.32.2/>
- [I11] Istio 1.31.6 release notes:
  <https://istio.io/latest/news/releases/1.31.x/announcing-1.31.6/>; upstream issue
  <https://github.com/istio/ztunnel/issues/2231>
- [S1] `istio/istio` `manifests/charts/istio-cni/values.yaml`:
  <https://github.com/istio/istio/blob/master/manifests/charts/istio-cni/values.yaml>
- [S2] `istio/istio` `manifests/helm-profiles/`:
  <https://github.com/istio/istio/tree/master/manifests/helm-profiles>
- [S3] `istio/istio` `pkg/security/security.go`:
  <https://github.com/istio/istio/blob/master/pkg/security/security.go>
- [S4] `istio/istio` `manifests/charts/ztunnel/templates/daemonset.yaml`:
  <https://github.com/istio/istio/blob/master/manifests/charts/ztunnel/templates/daemonset.yaml>
- [S5] `siderolabs/talos` Flannel manifest template:
  <https://github.com/siderolabs/talos/blob/main/internal/app/machined/pkg/controllers/k8s/internal/k8stemplates/flannel.go>
- [S6] `istio/istio` `tools/istio-iptables/pkg/README.md` (iptables binary selection):
  <https://github.com/istio/istio/blob/master/tools/istio-iptables/pkg/README.md>
- [T1] Sidero docs index: <https://docs.siderolabs.com/llms.txt>
- [T2] Talos, *Pod Security*: <https://docs.siderolabs.com/kubernetes-guides/security/pod-security>
- [T3] Talos, *Deploy Cilium CNI*:
  <https://docs.siderolabs.com/kubernetes-guides/cni/deploying-cilium>
- [T4] Talos, *Flannel CNI*: <https://docs.siderolabs.com/kubernetes-guides/cni/flannel>
- [T5] Talos 1.14, `KubeProxyConfig` reference:
  <https://docs.siderolabs.com/talos/v1.14/reference/configuration/kubernetes/kubeproxyconfig>
- [T6] `siderolabs/pkgs` arm64 kernel config:
  <https://github.com/siderolabs/pkgs/blob/main/kernel/build/config-arm64>
- [T7] `siderolabs/talos` issue 7380, *Istio 1.18 and Ambient Mesh Support for Talos Kubernetes*:
  <https://github.com/siderolabs/talos/issues/7380>
- [T8] `siderolabs/sbc-raspberrypi` (overlays `rpi_generic`, `rpi_5`; artifacts are firmware, DTB,
  U-Boot): <https://github.com/siderolabs/sbc-raspberrypi>
- [T9] Talos 1.14, *Support Matrix*:
  <https://docs.siderolabs.com/talos/v1.14/getting-started/support-matrix>
- [T10] Talos 1.14, *Cilium BGP*:
  <https://docs.siderolabs.com/talos/v1.14/networking/bgp/cilium>
- [T11] Talos, *Deploy Calico CNI*:
  <https://docs.siderolabs.com/kubernetes-guides/cni/deploy-calico>
- [T12] Talos 1.14, *MetalLB BGP*:
  <https://docs.siderolabs.com/talos/v1.14/networking/bgp/metallb>
- [C1] Cilium, *L2 Announcements / L2 Aware LB*:
  <https://docs.cilium.io/en/stable/network/l2-announcements/>
- [C2] Cilium, *Integration with Istio*:
  <https://docs.cilium.io/en/stable/network/servicemesh/istio/>
- [C3] Calico 3.33, *Istio Ambient Mode*:
  <https://docs.tigera.io/calico/latest/operations/istio/about-istio-ambient>
- [C4] Cilium, *LoadBalancer IP Address Management*:
  <https://docs.cilium.io/en/stable/network/lb-ipam/>
- [C5] Calico 3.33, *Advertise Kubernetes service IP addresses*:
  <https://docs.tigera.io/calico/latest/networking/configuring/advertise-service-ips>
- [C6] Calico Cloud, *L2 reachability for pods and services without BGP*:
  <https://docs.tigera.io/calico-cloud/networking/configuring/local-subnet-l2-reachability>
- [C7] Calico 3.33, *Deploy Istio Ambient Mode*:
  <https://docs.tigera.io/calico/latest/operations/istio/deploy-istio-ambient>
- [M1] MetalLB, *Network addon compatibility*:
  <https://metallb.io/installation/network-addons/>
- [A1] Registry image indexes, read 2026-12-18:
  `docker.io/istio/{ztunnel,install-cni,proxyv2,pilot}:1.32.2`, `quay.io/cilium/cilium:v1.20.6`,
  `docker.io/calico/node:v3.31.4`.
