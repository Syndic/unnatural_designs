# Infrastructure

The homelab's Kubernetes clusters, provisioned as code from `//infra/`, and how a change reaches
them.

## Language

**Dev cluster**:
The cluster that sees every change first, whether to the cluster itself or to something running on
it.
_Avoid_: staging, test cluster, Development (the UniFi network of that name)

**Prod cluster**:
The cluster for real use; it receives only changes that have run on the dev cluster.
_Avoid_: production (unqualified), Production (the UniFi network of that name)

**Promotion**:
Moving a change that has run on the dev cluster onto the prod cluster.
