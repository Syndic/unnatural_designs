# What the UDM-SE can offer the clusters: network boot, LoadBalancer IPs, isolation

Research for [#424](https://github.com/Syndic/unnatural_designs/issues/424), on the map
[#420](https://github.com/Syndic/unnatural_designs/issues/420). Read-only: nothing on the
controller was queried or changed. Sources were read on 2026-12-18.

The gateway is a UniFi Dream Machine Special Edition (UDM-SE). The most recent network snapshot
shows it on UniFi Network 10.6 and UniFi OS 5.1, which is the baseline for the version checks
below.

## Short answer

| Area | Possible | Not possible (or not documented) |
| --- | --- | --- |
| Network boot | Per-network DHCP options: a "Network Boot" pair (options 66 and 67), a TFTP server (66), and arbitrary options by option code. Each VLAN can carry its own values, so the dev cluster and prod cluster can boot different images. | Ubiquiti documents no matching on vendor class (60) or user class (77), no per-client options, and no TFTP or HTTP file serving on the gateway. Chain-loading by class has to happen somewhere other than the UDM-SE. |
| LoadBalancer IPs | BGP on the UDM-SE: uploaded FRR config, iBGP or eBGP, peers on a LAN network, ECMP via `maximum-paths`, peers restricted with `bgp listen range`. Layer-2 announcement (MetalLB L2, Cilium L2 announcements) needs nothing from the gateway. | No BGP-learned default route is installed. A route learned from one eBGP neighbour is re-advertised to the others unless a route map stops it. Ubiquiti does not describe Kubernetes peering as a use case, and documents no limits on peer or prefix count. |
| Isolation | Zone-based firewall: put each cluster network in its own custom zone (or filter Internal → Internal between the two networks), block dev ↔ prod in both directions, allow each one to External and to the Gateway. The NAS is reached on its own leg in each VLAN, which is switched rather than routed. | The one-click "Network Isolation" toggle cuts the network off from every other network, including the workstations that run `kubectl`/`talosctl`. The firewall cannot see node ↔ NAS traffic, because it never crosses the gateway. |

## 1. Network boot

### What the UDM-SE's DHCP server can hand out

The UDM-SE runs a DHCP server on every network (VLAN), enabled by default. Ubiquiti's DHCP article
lists the options the UniFi Network application pre-defines
([UniFi DHCP Server][dhcp]):

- UniFi Network application: option 43 (the controller "inform" address for adopting UniFi
  devices)
- NTP Server: option 42
- **Network Boot: options 66 and 67** (boot server and boot filename)
- Time Offset: option 2
- **TFTP Server: option 66**
- WPAD URL: option 252
- WINS Server: option 44

and says that "Additional custom options can be specified using the DHCP Option Code" ([UniFi
DHCP Server][dhcp]). Network 10.6.97 and 10.6.101 both list "Improved DHCP Options validation"
([10.6.97][rn-10-6-97], [10.6.101][rn-10-6-101]), so the custom-option form validates its input.
Ubiquiti does not document which value types it accepts (IP, text, hex).

Because options are set per network, the Development and Production VLANs can carry different
boot servers or filenames. This is how the dev cluster and prod cluster would boot different
images.

### What it cannot do (as documented)

- **No class matching.** Ubiquiti's DHCP documentation describes options set per network and
  nothing else ([UniFi DHCP Server][dhcp]). It says nothing about conditional options keyed on
  vendor class (option 60), user class (option 77) or client architecture (option 93), and
  nothing about per-client options. The usual iPXE chain-load (hand the firmware an iPXE binary,
  then hand iPXE a script once its user class says "iPXE") therefore cannot be expressed on the
  UDM-SE. This is an absence in the documentation rather than a documented refusal, but no
  Ubiquiti source offers the feature.
- **No boot-file server.** The DHCP and gateway articles describe pointing clients *at* a
  TFTP server. None describes the gateway serving TFTP or HTTP itself. The files have to live
  elsewhere (the NAS, per #423).
- **DHCP relay is documented only for L3 switches.** "DHCP Relay - Forward DHCP requests to
  another DHCP server" appears as a feature of Layer 3 UniFi switches ([Layer 3 Routing][l3]).
  The help centre has no article on relay from the gateway itself.

### How this meets the CM5 bootloader

What the Raspberry Pi bootloader asks of DHCP limits which of the above matters:

- Raspberry Pi's documented network boot flow (written around the older boot ROM) sends option 60
  `PXEClient:Arch:00000:UNDI:002001` and lists receiving a DHCP proxy reply as an optional step. In the reply, "Vendor-Option Option 43 contains the important part
  of the reply. This must contain the string \"Raspberry Pi Boot\"" ([Raspberry Pi network
  boot][rpi-netboot]).
- The EEPROM bootloader's `PXE_OPTION43` setting "Overrides the PXE Option43 match string with a
  different string", with default `Raspberry Pi Boot` ([Raspberry Pi bootloader
  configuration][rpi-eeprom]).
- `TFTP_IP` "overrides the server-ip from the DHCP request", and Raspberry Pi suggests it for
  "home networks because tftpd-hpa can be used instead of dnsmasq where broadband router is the
  DHCP server" ([Raspberry Pi bootloader configuration][rpi-eeprom]). Setting `TFTP_IP` together
  with `CLIENT_IP`, `SUBNET` and `GATEWAY` skips DHCP entirely.
- HTTP boot (boot mode 7, `HTTP_HOST`) downloads `boot.img` and `boot.sig` over HTTP. "All HTTP
  downloads must be signed", and a self-hosted image needs your public key in the EEPROM
  ([Raspberry Pi HTTP boot][rpi-http]).

The combinations that follow from this:

1. **UDM-SE only.** Set option 66 (TFTP server) on each cluster network, and set option 43 as a
   custom option carrying `Raspberry Pi Boot`. Two things are unverified. First, whether the
   custom-option form accepts code 43 alongside UniFi's own option 43. Second, whether it can
   encode the value the way the Pi expects: Raspberry Pi's capture shows PXE sub-options, but the
   prose says only that option 43 "must contain the string". The VLAN carries no UniFi devices to
   adopt, so taking option 43 there would not collide with adoption. Both are worth a read-only
   look at the custom-option form before relying on this.
2. **UDM-SE for the address, EEPROM for the rest.** `TFTP_IP` in each node's EEPROM names the boot
   server, so the UDM-SE only has to hand out leases. The documentation does not say whether the
   option 43 match is still enforced when `TFTP_IP` is set.
3. **proxyDHCP on the NAS.** The UDM-SE hands out addresses and a proxyDHCP service elsewhere (for
   example dnsmasq) supplies option 43 and the boot server. This is also where class matching
   becomes possible. It collides with **DHCP Guarding**: with guarding on, "DHCP offers will be
   blocked from all but the specified DHCP server", and the form takes "the IP address of your
   trusted DHCP server", in the singular ([Duplicate IP Addresses and Rogue DHCP
   Servers][guarding]). Guarding needs UniFi switches and is on by default ("Blocks unauthorized
   DHCP servers and is enabled by default", [UniFi Switch Settings][switch-settings]), and the
   network snapshot shows DHCP snooping enabled. Whether a proxyDHCP reply counts as a blocked
   "offer" has to be tested, not assumed.
4. **HTTP boot.** DHCP supplies an address only. The trade is signing every boot image and
   keeping a public key in each node's EEPROM, which a public EEPROM update wipes ([Raspberry Pi
   HTTP boot][rpi-http]).

Which of these #421 picks is its call. What this ticket settles is that options 1 and 2 need
nothing from the UDM-SE beyond per-network options, and option 3 needs DHCP Guarding to let the
proxy through.

## 2. LoadBalancer IPs

### BGP on the UDM-SE

- **Supported on this hardware.** The UDM-SE supports BGP "with UniFi OS version 4.1.13 or newer"
  ([UniFi BGP][bgp]). The gateway is on UniFi OS 5.1.
- **Configured as an FRR file.** "BGP is enabled by uploading a configuration text file in FRR
  BGP format. The file needs to be created manually" ([UniFi BGP][bgp]). The upload lives under
  Settings > Routing > BGP, and learned routes show in Settings > Policy Engine > Routing Table
  ([BGP over MPLS and Private Connections][bgp-mpls]). Network 10.4 announced "Native eBGP support
  within Routing Table", framed as "eBGP for ISP peering" ([Introducing UniFi Network
  10.4][blog-10-4]), and 10.5.67 lists "Improved validation when configuring BGP"
  ([10.5.67][rn-10-5-67]).
- **Internal peers are a documented use.** "Set up neighbors with other gateways or L3 switches
  in the same AS and exchange routes internally" ([UniFi BGP][bgp]). The MPLS article recommends
  putting a peer on a **LAN** interface, which lands in the Internal zone ([BGP over MPLS and
  Private Connections][bgp-mpls]). Kubernetes nodes are not named as peers anywhere, but nothing
  in the FRR model distinguishes a node from a router.
- **The features MetalLB/Cilium BGP need are documented** ([BGP over MPLS and Private
  Connections][bgp-mpls]):
  - "Equal Cost Multipath (ECMP) is supported with maximum-paths." MetalLB's BGP mode only load
    balances across nodes "Assuming your routers are configured to support multipath"
    ([MetalLB BGP][metallb-bgp]).
  - "BGP cannot be bound to a single interface. To control which routers may connect, use
    `bgp listen range <network> peer-group <group>`." That gives each cluster's VLAN a peer
    group without listing every node.

### Limits and gotchas

- **Dev and prod routes leak between peers by default.** "Networks received from one eBGP
  neighbor are advertised to your other eBGP neighbors without additional configuration. Use
  outbound route maps to limit what each neighbor receives" ([BGP over MPLS and Private
  Connections][bgp-mpls]). If the two clusters peer as separate eBGP ASes, each would learn the
  other's LoadBalancer prefixes unless outbound route maps deny them. Routes are not reachability:
  the firewall still blocks the traffic. But the route maps belong in the config from the start.
- **Placement rule.** "Any additional configuration lines such as Prefix Lists or Route Maps must
  be placed at the bottom of the file after exiting out of the router bgp section" ([UniFi
  BGP][bgp]).
- **No default route from BGP.** "A UniFi Gateway does not install a default route received from
  a BGP neighbor" ([BGP over MPLS and Private Connections][bgp-mpls]). This doesn't matter here.
  The clusters only advertise service prefixes.
- **Undocumented:** the maximum number of neighbours or prefixes; whether more than one BGP
  entry (a file per cluster) can be active at once; BFD; and how the zone-based firewall
  classifies traffic to a BGP-learned prefix. A LoadBalancer prefix is not a UniFi "network", so
  it has no zone assignment of its own. It probably inherits the zone of the interface it is
  routed out of, but no Ubiquiti source says so. Policies can match it by IP either way.
- **Disruption on node change.** In BGP mode "when a cluster node goes down, you should expect
  all active connections to your service to be broken", because the router's hashing is
  per-connection and unstable ([MetalLB BGP][metallb-bgp]).

### Layer-2 announcement instead

- MetalLB L2: "one node assumes the responsibility of advertising a service to the local
  network", answering ARP (IPv4) or NDP (IPv6). "Layer 2 does not implement a load balancer",
  only failover, so ingress bandwidth is that of one node. It "will work on any Ethernet network,
  with no special hardware required, not even fancy routers" ([MetalLB L2][metallb-l2]).
- Cilium L2 announcements behave the same way ("for each service one node at a time will respond
  to ARP/NDP queries"). They require kube-proxy replacement mode and are "incompatible with the
  `externalTrafficPolicy: Local`" ([Cilium L2 announcements][cilium-l2]). Cilium also has a BGP
  control plane for the BGP route ([Cilium BGP control plane][cilium-bgp]). Which CNI is #425's
  question.
- From the UDM-SE's side, L2 needs only a slice of each cluster VLAN's subnet kept out of that
  network's DHCP range. Because the addresses sit inside a UniFi network, they fall unambiguously
  into that network's zone, so the firewall question above doesn't arise.

With 1 GbE nodes, the L2 single-node ceiling is 1 Gb/s per service. BGP with ECMP spreads
connections across nodes, at the cost of an FRR file on the gateway.

## 3. Isolation between the dev cluster and the prod cluster

### The model

- Zones group networks. "Network interfaces are limited to a single zone", custom zones can be
  created, and there is "a maximum of 30 zones" ([Zone-Based Firewalls][zbf]).
- Built-in defaults: Internal → Internal, External, Gateway, VPN: **Allow All**. Internal ↔
  Internal traffic is allowed unless a policy says otherwise ([Zone-Based Firewalls][zbf]).
- Filtering *within* a zone is supported: "it is also possible to filter within the same zone,
  for example Internal to Internal. This is useful when there are multiple networks assigned to a
  zone" ([Zone-Based Firewalls][zbf]).
- Policies match on "Any, Device, Network, IP or MAC", port or port object, app/domain/region,
  plus IP version, protocol and connection state. Actions are Allow (optionally "Auto Allow
  Return Traffic"), Block and Reject. Custom policies precede built-in ones and can be reordered
  ([Zone-Based Firewalls][zbf]).
- "Blocking traffic to the gateway zone may disrupt critical network functions like DHCP and DNS"
  ([Zone-Based Firewalls][zbf]). Network boot and BGP make that list longer here.
- Requirements: Network 9.0+ and gateway 4.1+ ([Zone-Based Firewalls][zbf]). Migrating is
  "Security > Traffic & Firewall Rules … Upgrade" and takes seconds with no downtime ([Migrating
  to Zone-Based Firewalls][zbf-migrate]). From Network 11.0 "all sites are automatically migrated
  to Zone-Based Firewall" ([11.0.97][rn-11-0-97]). So a site still on the legacy firewall under
  10.x lands here at the 11.x upgrade regardless.

### "Each cluster reaches the NAS and the internet; dev and prod cannot reach each other"

A shape that expresses this, with one zone per cluster:

| Source → Destination | Policy |
| --- | --- |
| Dev cluster → External | Allow |
| Prod cluster → External | Allow |
| Dev cluster → Gateway, Prod cluster → Gateway | Allow DHCP, DNS, NTP, and TCP 179 if BGP is used. Easiest is to allow all, as Internal → Gateway does. |
| Dev cluster ↔ Prod cluster | Block, written explicitly in **both** directions ("limiting of traffic is done in both directions", [Zone-Based Firewalls][zbf]) |
| Internal (workstations) → Dev cluster, Prod cluster | Allow (with Auto Allow Return Traffic) for the Kubernetes and Talos APIs and the LoadBalancer IPs |
| Dev cluster, Prod cluster → Internal | Block, apart from whatever the clusters must start themselves |

Notes on it:

- **The NAS needs no firewall policy if nodes use its address on their own VLAN.** The NAS has a
  data NIC on each of the Development and Production VLANs, so node ↔ NAS traffic is switched
  inside the VLAN and never reaches the gateway. The flip side is that the gateway cannot enforce
  anything there. The NAS is a dual-homed host on both clusters' networks, so keeping it from
  becoming a path between them (no forwarding, per-VLAN exports, reply-path routing) is #423's
  concern, not the UDM-SE's.
- **Custom zones vs. filtering inside Internal.** Ubiquiti's article does not state what a new
  custom zone's default policies are towards the other zones. Writing the block policies
  explicitly makes the outcome independent of that default. Keeping both networks in Internal
  and adding Internal → Internal block policies between them also works, as the
  within-zone-filtering quote shows. That shape is smaller, but it leaves both clusters at
  Internal's allow-all towards every other internal network.
- **"Network Isolation" is the wrong tool.** It "automatically configures the necessary firewall
  rules to block inter-VLAN traffic" ([Implementing Network and Client Isolation][isolation]) and
  isolates "this network/VLAN from all other networks/VLANs" ([Best Practices: Guest
  WiFi][guest]). That also cuts the clusters off from the workstations that administer them.
  Release notes show it reaching across zones ("Isolated Networks did not isolate traffic to the
  VPN zone", fixed in [11.0.97][rn-11-0-97]).
- **Switch ACLs are a second layer, not a substitute.** "L3 Network Isolation (ACL)" blocks IPv4
  between networks in the switches ([UniFi Switch Settings][switch-settings]; [Implementing
  Network and Client Isolation][isolation]). It works without the gateway, but it is as blunt as
  the toggle above.
- **BGP interacts with this.** Peering from a custom zone needs TCP 179 to the Gateway zone. The
  route leak described under LoadBalancer IPs is a routing-table concern, separate from the
  firewall, which still decides reachability.

## Open points to verify before building on this

These are read-only checks in the UI, or tests on a throwaway network. None needs a change to
anything live:

1. Does the custom DHCP option form accept code 43 with a text value, and what does it put on the
   wire?
2. Does DHCP Guarding (and the DHCP snooping shown in the snapshot) drop a proxyDHCP reply from
   the NAS?
3. Can more than one BGP configuration be active, so each cluster has its own file? Or does one
   file carry both peer groups?
4. What default policies does a newly created custom zone get towards Internal, External and
   Gateway?
5. Has this site already been migrated to the zone-based firewall?

[dhcp]: https://help.ui.com/hc/en-us/articles/360012097513-UniFi-DHCP-Server
[guarding]: https://help.ui.com/hc/en-us/articles/19154105498007-Duplicate-IP-Addresses-and-Rogue-DHCP-Servers
[switch-settings]: https://help.ui.com/hc/en-us/articles/33402927617047-UniFi-Switch-Settings
[l3]: https://help.ui.com/hc/en-us/articles/360042281174-Layer-3-Routing
[bgp]: https://help.ui.com/hc/en-us/articles/16271338193559-UniFi-Border-Gateway-Protocol-BGP
[bgp-mpls]: https://help.ui.com/hc/en-us/articles/44199240807703-Configuring-BGP-over-MPLS-and-Private-Connections
[zbf]: https://help.ui.com/hc/en-us/articles/115003173168-Zone-Based-Firewalls-in-UniFi
[zbf-migrate]: https://help.ui.com/hc/en-us/articles/28223082254743-Migrating-to-Zone-Based-Firewalls-in-UniFi
[isolation]: https://help.ui.com/hc/en-us/articles/18965560820247-Implementing-Network-and-Client-Isolation-in-UniFi
[guest]: https://help.ui.com/hc/en-us/articles/23948850278295-Best-Practices-Guest-WiFi
[blog-10-4]: https://blog.ui.com/article/introducing-unifi-network-10-4
[rn-10-5-67]: https://community.ui.com/releases/UniFi-Network-Application-10-5-67/375288b9-a4b4-46f1-a19d-5c787d342c2b
[rn-10-6-97]: https://community.ui.com/releases/UniFi-Network-Application-10-6-97/ef8cd545-b479-4fac-bdc5-cabdd91692de
[rn-10-6-101]: https://community.ui.com/releases/UniFi-Network-Application-10-6-101/05283624-0980-4dd7-b8d6-9fa5c4e28da4
[rn-11-0-97]: https://community.ui.com/releases/UniFi-Network-Application-11-0-97/15662d06-8122-44e2-a1ba-af5d71b8a045
[rpi-netboot]: https://www.raspberrypi.com/documentation/computers/raspberry-pi.html#network-booting
[rpi-eeprom]: https://www.raspberrypi.com/documentation/computers/raspberry-pi.html#raspberry-pi-bootloader-configuration
[rpi-http]: https://www.raspberrypi.com/documentation/computers/raspberry-pi.html#http-boot
[metallb-l2]: https://metallb.universe.tf/concepts/layer2/
[metallb-bgp]: https://metallb.universe.tf/concepts/bgp/
[cilium-l2]: https://docs.cilium.io/en/stable/network/l2-announcements/
[cilium-bgp]: https://docs.cilium.io/en/stable/network/bgp-control-plane/bgp-control-plane/
