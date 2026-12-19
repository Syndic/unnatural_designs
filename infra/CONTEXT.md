# Infrastructure

The homelab's Kubernetes clusters, provisioned as code from `//infra/`: the nodes they run on, the
platform each cluster provides, and how a change reaches them.

## Language

### Hardware

**Node**:
One Raspberry Pi Compute Module 5 seated in its carrier board: the unit that joins a cluster. Nodes
are diskless.
_Avoid_: Pi, server, host, machine

**Rack**:
One of the three places nodes are mounted (NetCloset, EastMech, MediaCloset), each holding three
nodes that share a switch and a power source.
_Avoid_: closet, site

**NAS**:
The TrueNAS host that serves every node's boot image and persistent storage.
_Avoid_: TrueNAS (the product, not the role), storage server

### Clusters

**Dev cluster**:
The cluster that sees every change first, whether to the platform or to a workload.
_Avoid_: staging, test cluster, Development (the UniFi network of that name)

**Prod cluster**:
The cluster workloads run on for real use; it receives only changes that have run on the dev
cluster.
_Avoid_: production (unqualified), Production (the UniFi network of that name)

**Promotion**:
Moving a change that has run on the dev cluster onto the prod cluster.
_Avoid_: deploy, release

**Platform**:
Everything a cluster provides to workloads: Kubernetes itself and the networking, storage, mesh,
GitOps and monitoring layered onto it.
_Avoid_: infrastructure, the stack

**Workload**:
Something run on the platform for its own sake, rather than as part of the platform.
_Avoid_: service (collides with the Kubernetes Service object), app
