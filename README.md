# platform-gitops

[Português](README.pt.md) · English

Everything that **extends the cluster**, delivered by Argo CD. Applications and
microservices live in a separate repository with different privileges — see
[Boundary](#boundary).

The cluster itself, Argo CD, and the AWS-side plumbing come from
[`eks-terraform`](https://github.com/gulinux86/eks-terraform).

How every repository's pipelines fit together, with diagrams: [Pipelines](PIPELINES.md).

## Three rules

**1. No `kind: Secret` in this repository.** A Secret's `data` is base64, not
encryption — anyone can decode it in one command, and this repository is public.
Real secrets go to AWS Secrets Manager and are referenced with an `ExternalSecret`,
so Git holds the pointer and never the value. The External Secrets Operator
(`components/external-secrets/`) reads `apps/*` with one identity (EKS Pod Identity,
bound in eks-terraform) through one `ClusterSecretStore`, `aws`, so admitting an
application never needs Terraform. What stops one application reading another's
secrets is an admission policy (`components/policies/tenant-secrets.yaml`): in
`app-<name>`, an `ExternalSecret` may name only keys under `apps/<name>/`, and
`SecretStore`s, `PushSecret`s and generators — which would act with the operator's
credentials — are refused.
Platform components' own secrets (Backstage) live under `platform/*`, served by a
second store, `aws-platform`, that only namespaces labelled
`platform/platform-secrets: "true"` may use — a label no tenant namespace can carry.

**2. Nothing here creates an AWS resource.** No `type: LoadBalancer`, no
`kind: Ingress`. A resource a controller creates from a manifest never enters
Terraform state, so nothing can destroy it in order — see
[Where the traffic comes from](#where-the-traffic-comes-from) for the four failed
teardowns that established this.

**3. Anything installed here is platform.** If a team owns it and ships it, it
belongs in the application repository.

## Boundary

The split is enforced by Argo CD `AppProject`s, which live in Terraform rather than
here — a permission boundary stored in the repository it governs can be widened by
anyone who can commit to it.

| | `platform` project | `apps` project |
|---|---|---|
| Source | this repository | the application repository |
| Cluster-scoped resources (CRDs, ClusterRole, Namespace) | allowed | **denied** |
| ResourceQuota, LimitRange, NetworkPolicy, Role, RoleBinding | allowed | **denied** |
| Destination namespaces | any | the `app-*` prefix |

So a manifest in the application repository cannot install a CRD, grant itself a
ClusterRoleBinding, or escape its namespace. Argo CD refuses before applying.

## Layout

```
apps/          one Application per component — the "where and in what order"
components/    chart values and manifests    — the "what"
tenants/       a chart admitting applications — see Onboarding an application
onboarding/    the skeletons a new service's repository starts from (onboard-app)
```

Separating them means changing a chart version touches one file and never the
orchestration.

## Onboarding an application

An application is two files, one per repository, created once. No Terraform, no AWS
account ID, no change to Argo CD.

| Repository | File | Holds |
|---|---|---|
| [`app-gitops`](https://github.com/gulinux86/app-gitops) | `apps/<name>/values.yaml` | how it runs: image, port, route, resources, secrets |
| this one | `tenants/registry/<name>.yaml` | what it may do: namespace, mesh, gateway, secrets, its Application |

**Order:** app-gitops first — this repository's CI checks that the values file exists
there. Then the application's own code repository releases through ci-templates'
[`service-release`](https://github.com/gulinux86/ci-templates#service-release): every
push to its `main` builds, scans, pushes to ECR and opens a pull request in app-gitops
changing only `image:`. Nothing here changes on a release.

Reference: [`hello-api`](https://github.com/gulinux86/hello-api)
(`tenants/registry/hello-api.yaml`, `app-gitops/apps/hello-api/`).

### Automated: `onboard-app`

`.github/workflows/onboard-app.yml` does all of the above from its inputs — name,
team, language, route (default `/<name>`), CPU and memory (optional), secrets — and is
what Backstage calls:

1. creates `<owner>/<name>` from `onboarding/skeleton/` and sets its release secrets.
   `common/` (catalog entry, docs, release workflow) plus one language's code:
   `go/` (hello-api, parameterised), `python/` (FastAPI) or `node/` (Express). Each
   keeps the same contract — port 8080, `/healthz`, `/readyz` turning 503 on
   shutdown, graceful SIGTERM, numeric non-root user, read-only root filesystem,
   tests run by the image build, base images pinned by digest. With no memory asked
   for, Python and Node.js get 128Mi in their values and Go keeps the chart's 64Mi;
2. the push starts its first release: build, scan, push to ECR. Not onboarded yet,
   so `service-release` stops there and leaves the image as an artifact;
3. opens `apps/<name>/values.yaml` in app-gitops with that image, waits for the
   required checks, merges;
4. opens `tenants/registry/<name>.yaml` here, same; Argo CD deploys `app-<name>`.

```bash
gh workflow run onboard-app.yml -R gulinux86/platform-gitops -f name=orders -f team=platform
```

Re-running resumes: a repository with the `platform-onboarded` topic is its own.
Credentials, all in the `onboarding` environment, deployable from `main` only:
`ONBOARD_TOKEN`, a fine-grained token that can create repositories (a GitHub App
cannot, on a personal account), and the three release secrets it copies into the new
repository. The token needs all repositories, with read and write on Actions,
Administration, Contents, Pull requests, Secrets and Workflows.

### `tenants/registry/<name>.yaml`

```yaml
name: orders          # required; the file must be orders.yaml
team: checkout        # required
gateway: true         # routes attach to the shared gateway
secrets: true         # may read apps/orders/* in Secrets Manager
manifests: false      # also sync apps/orders/manifests/
# services: [api, worker]
# revision: main
# quota: {cpu: "8", memory: 16Gi, pods: 60}
```

| Key | Default | Effect |
|---|---|---|
| `name` | — | Namespace and Application `app-<name>`; values at `apps/<name>/`. Lowercase, digits, hyphens. |
| `team` | — | Label `platform/team` on the Namespace. |
| `gateway` | `false` | Label `gateway-access: "true"`: the shared gateway accepts its HTTPRoutes. Required when a values file sets `route:`. |
| `secrets` | `false` | Label `platform/secrets: "true"`: the `ClusterSecretStore` `aws` serves the namespace, confined to `apps/<name>/*` by `components/policies/tenant-secrets.yaml`. |
| `manifests` | `false` | Also syncs `apps/<name>/manifests/` (plain YAML that is not a service). |
| `services` | — | One Application per service, `app-<name>-<svc>`, from `apps/<name>/<svc>/values.yaml`, all in `app-<name>`. Without it: one service, `apps/<name>/values.yaml`. |
| `revision` | `main` | app-gitops revision to follow (default in `tenants/values.yaml`). |
| `quota` | 4 CPU, 8Gi, 30 pods | What the whole namespace may request; set only the keys that differ. CI refuses a tenant whose services do not fit at `maxReplicas` plus one surge pod. |

Any other key fails the render. Every namespace joins the ambient mesh,
enforces Pod Security `restricted` and admits no LoadBalancer or NodePort Service.

The Namespace and Application live here, not in app-gitops, on purpose: the `apps`
project cannot create a Namespace, and an Application names its own project — a
repository that could write one could name `platform`.

### Self-service changes

More workflows, each behind a Backstage template, each a pull request merged once
its required checks pass:

| Workflow | Template | Changes |
|---|---|---|
| `app-resources.yml` | Ajustar recursos | `resources` and `autoscaling` in `apps/<name>/values.yaml` (app-gitops) |
| `app-secret.yml` | Adicionar segredo | `secrets: true` in the registry, then a `secrets:` entry in the values. The value is created in Secrets Manager beforehand (`apps/<name>/<key>`), never passed as an input |
| `app-env.yml` | Variável de ambiente | one `env:` entry in the values, set or removed. Plain configuration — the value is in Git; a name already under `secrets:` is refused |
| `app-rollback.yml` | Voltar versão | `image:` in the values, back to an image the file pinned before (its Git history). Holds until the service's next release |
| `app-route.yml` | Rotas e health checks | `route.path`, `route.additionalPaths`, `port`, `readiness`, `liveness`. A path another service routes is refused |
| `offboard-app.yml` | Remover serviço | the reverse of `onboard-app`: the tenant here, then `apps/<name>/` in app-gitops, then the repository archived (default), deleted or kept. ECR images and Secrets Manager values stay |

All of them accept a `request_id` input and put it in their run-name: that is how
Backstage's `platform:github:dispatch-and-wait` action finds the run it started and
follows it. Their shared pull-request logic is `scripts/workflows/propose.sh`.

## Sync waves

Argo CD does not infer ordering. A CRD and an instance of it applied together is a
race, and the instance usually loses. The `argocd.argoproj.io/sync-wave`
annotation makes the order explicit:

| Wave | Component | Why here |
|---|---|---|
| 0 | Gateway API CRDs | `Gateway` and `HTTPRoute` are instances of these |
| 0 | Admission policies | Built into the API server; must exist before wave 11 admits any workload |
| 1 | cert-manager | Prerequisite for the ADOT operator and for issued TLS |
| 1 | External Secrets Operator | Turns Secrets Manager entries into Secrets; before anything that consumes one |
| 2 | ClusterSecretStore `aws` | An instance of wave 1's CRDs; before wave 11's tenants use it |
| 2 | istio-base | Istio's CRDs and cluster roles |
| 3 | istiod | Control plane, `profile: ambient` |
| 4 | istio-cni | Node redirection — ambient has no sidecar to intercept |
| 5 | ztunnel | The per-node proxy that replaces sidecars |
| 6 | example Gateway | Proves the path end to end; delete once real routes exist |
| 7 | Karpenter | Provisions nodes for pods that do not fit |
| 8 | EC2NodeClass + NodePool | Instances of wave 7's CRDs, so they follow it |
| 9 | kube-prometheus-stack | The platform starts reporting on itself |
| 10 | Kiali | Reads Prometheus, so it follows it |
| 11 | `tenants` | Application onboarding from `tenants/`; their pods need wave 8's NodePool and wave 6's gateway |

## Where the traffic comes from

Nothing in this repository creates an AWS resource, and that is a rule rather than
a coincidence.

The `Gateway` in `components/examples/` sets its generated Service to `ClusterIP`.
Istio's default is `LoadBalancer`, and the AWS Load Balancer Controller answers a
LoadBalancer Service by creating a network load balancer — one that Terraform never
records, whose interfaces then hold the private subnets, and whose subnets hold the
VPC. Four consecutive `terraform destroy` runs failed exactly that way before this
was changed.

The load balancer now lives in
[`eks-terraform`](https://github.com/gulinux86/eks-terraform)
(`workload/modules/platform-ingress`) and reaches these pods through a
`TargetGroupBinding` that Terraform applies. So the edge is still an AWS load
balancer; it simply belongs to the layer that can also destroy it.

```
here (Argo CD)                    eks-terraform (Terraform)
──────────────                    ─────────────────────────
Gateway                           aws_lb  (internal ALB)
   │ istiod                       aws_lb_target_group
   ▼                              aws_lb_listener
Service: ClusterIP  ◀──registers──  TargetGroupBinding
Deployment (gateway pods)
```

The `ClusterIP` is forced through `spec.infrastructure.parametersRef` pointing at a
ConfigMap with a strategic merge patch — Istio's documented customisation path for
Gateway API. The `networking.istio.io/service-type` annotation is widely cited and
would be shorter, but it does not appear in Istio's annotation reference, and a
teardown guarantee should not rest on undocumented behaviour.

This is what rule 2 is protecting. The other half of it: **a new edge is a
Terraform change**, not a manifest. For one shared gateway that is the intended
trade; it would be the wrong one for a platform giving each team its own edge.

The ConfigMap must live in the `Gateway`'s namespace. Istio ignores a
`parametersRef` pointing outside it *silently*, and the Service reverts to
`LoadBalancer`.

## Availability through a node roll

Every node is replaced in an EKS upgrade, and every request crosses the same few
components on the way in: the ALB, the gateway pods, istiod (which issues the
certificate a new pod's ztunnel needs before it can connect) and CoreDNS. An
application with three replicas and a PDB is only as available as the least
protected of those. So each runs **at least two replicas, spread hard across nodes
and soft across zones, under a PDB allowing one out**:

| Component | Where it is set |
|---|---|
| Gateway | `components/examples/gateway.yaml` — `deployment`, `horizontalPodAutoscaler` (2–4) and `podDisruptionBudget` patches in the ConfigMap |
| istiod | `components/istio/istiod.yaml` — HPA 2–4 (`autoscaleMin`/`autoscaleMax`); the chart renders the PDB only above one |
| Karpenter | `components/karpenter/values.yaml` — `replicas: 2`; the chart adds the required anti-affinity, a zone spread and the PDB. No HPA: a leader-elected singleton |
| CoreDNS, AWS Load Balancer Controller | `eks-terraform` — EKS add-on configuration and the controller's chart values |

The gateway and istiod also scale on CPU, and scale down one pod a minute after five
calm minutes: a removed gateway pod sleeps 40s while the ALB deregisters it, and a
removed istiod replica sends every proxy it served to the others for a full push.
The zone spread is `ScheduleAnyway` deliberately — a hard one would leave
replacements Pending in the very zone outage it exists for, since the lost zone's
nodes still count as a domain until they are deleted. Both PDBs use
`unhealthyPodEvictionPolicy: AlwaysAllow`, so a pod that is not Ready never blocks a
drain.

The gateway also has three things that are about the ALB rather than about
Kubernetes:

- a readiness gate (the namespace's `elbv2.k8s.aws/pod-readiness-gate-inject` label),
  so a new pod is not Ready until the ALB sees its target healthy;
- a 40-second `preStop` sleep (grace period 60), so a terminating pod keeps serving
  until the ALB has deregistered it — even when the Load Balancer Controller is
  changing leader, which took 21s once;
- a node affinity to Karpenter's nodes, so it is never drained together with the
  controller that deregisters it. The controller runs on the system node group; a
  gateway pod there was drained in the same moment as the controller's leader in the
  second 1.35 → 1.36 rehearsal, and three requests reached a stopped pod. On
  Karpenter's nodes the gateway moves in the upgrade's last phase, after the system
  nodes have settled.

`eks-upgrade` in `eks-terraform` refuses to start while any of these falls short —
fewer than two Ready replicas, all on one node, no PDB allowing a disruption, or a
gateway pod without its readiness gate. Two of those are what a *fresh* cluster's
bootstrap order leaves behind, not a wrong setting here: replicas placed while only one
node had registered (a topology spread never moves a pod once placed), and gateway
pods created before the TargetGroupBinding that injects their gate. The upgrade
restarts just those Deployments before it begins. It then probes this path through
the ALB for the whole run: the first 1.35 → 1.36 rehearsal with these settings served
6,826 requests with none failed; the second, 7,676 with three failed, which is what
the affinity and the longer sleep above fix — the run after them served 7,113 with none
failed.

Change any of the settings above and the next upgrade will say so before it touches
the cluster — the list it checks is `CRITICAL` in `scripts/eks-upgrade.sh`.

### The same floor for applications

Applications get it from `charts/service` in `app-gitops`: an HPA (3–6), a PDB, a
hard hostname spread and a soft zone spread. The API server enforces the parts that
fit in one object through a `ValidatingAdmissionPolicy`
(`components/policies/workload-resilience.yaml`): every Deployment and StatefulSet in
an `app-*` namespace needs the hostname spread with `DoNotSchedule`, a zone spread, and
CPU and memory requests on every container. That catches what the chart cannot — plain
manifests, a vendored chart, a manual `kubectl apply`.

Replica count and the PDB are not in it: an autoscaled Deployment reaches the API
server with `replicas` defaulted to 1, and whether a PDB covers a workload is a
question about another object. The chart's schema and `eks-upgrade` hold those.

A workload that is not a service opts out with the annotation
`platform/resilience-exempt: "<why>"`; an empty reason does not count.

## Capacity

Nodes arrive when pods need them. A `NodePool` says what may be provisioned and how
much; an `EC2NodeClass` says what a node is made of. Both reference AWS by name or
by tag — never by ARN — for the same reason the controller uses Pod Identity: this
repository is public.

Four things about that pair are worth knowing before changing them.

**The instance list is explicit, and that is not the general advice.** AWS
recommends breadth: the more types Karpenter may use, the better EC2 optimises, and
the wider the pool Spot draws from. This account is on the **AWS Free Plan**, where
anything not free-tier eligible is refused outright — expressed as categories, the
whole `CreateFleet` fails with `InvalidParameterCombination`. Two types survive that
filter with enough memory to be useful. Delete the list and restore categories the
day the account leaves the Free Plan.

**`karpenter.sh/` is a reserved tag prefix.** Keys under it are dropped from
`spec.tags` silently — no error, no warning, no event, while a custom tag beside
them applies normally. The selectors above use `karpenter.sh/discovery` and are
correct: those match a tag Terraform put on the *subnets and security groups*, which
is a different thing from tagging an instance.

**Consolidation constrains workloads, not just nodes.** Karpenter packs by
*requests*, so a pod that bursts above its memory request can land on a node that
cannot hold it. Set `requests` equal to `limits` for non-CPU resources on anything
that runs here.

**A drain has a deadline.** Expiry (`expireAfter: 24h`) is forceful in Karpenter v1:
the node is cordoned whatever its pods say, and without `terminationGracePeriod` a pod
whose PDB never allows an eviction would keep it draining for good — drift too, which
would hang eks-upgrade's last phase. After 30 minutes the remaining pods are deleted,
PDB or not. A workload that cannot afford that needs two replicas, not a stricter PDB.

## Observability

Prometheus, Grafana and Kiali, in the cluster rather than in AWS. The reason is Kiali:
it reads Istio telemetry from Prometheus, and the mesh is the specific thing that was
invisible — ambient has no sidecar to inspect, so until this existed the mesh was
evidenced only by requests succeeding.

**Three things the chart ships are deliberately not installed.** Alertmanager has no
destination here — no Slack, no PagerDuty, no on-call — and unconfigured it would make
alerting look present when a failure would reach nobody. The etcd, scheduler,
controller-manager and kube-proxy rules go with it, along with their scrape targets:
EKS manages those and does not expose them, so they would be permanently-down targets
firing alerts nobody can act on.

**Retention is hours and there is no volume.** This environment is destroyed between
sessions, so metrics do not survive a teardown. That is also most of what makes
Prometheus light enough to fit beside everything else on two nodes.

### L7 metrics come from the gateway

This is the ambient detail that matters for anything added here:

```
ztunnel   L4   istio_tcp_* — connections, bytes.  No status codes.
gateway   L7   istio_requests_total — what Kiali draws its graph from
waypoint  L7   the same, for pod-to-pod traffic — not deployed
```

With only istiod and ztunnel scraped, `istio_requests_total` did not exist and Kiali
had nothing to draw. The gateway pod is scraped on `:15020` for that reason.

Pod-to-pod request detail needs a waypoint per namespace — the L7 cost described
below. Without one, Kiali shows TCP connections between workloads rather than
requests.

### Kiali needs traffic

Its graph comes from counters that only move while requests flow. A quiet cluster
renders an empty topology, which looks like a mesh problem and is not one. Generate
traffic through the gateway before opening it.

## Why ambient, not sidecars

Ambient moves mTLS and L4 authorization to one `ztunnel` pod per node, instead of
adding a proxy container to every application pod. On a two-node cluster that is
two pods rather than one per workload — and pods, not CPU, are the binding
constraint here: the VPC CNI caps each node by ENI capacity.

The cost is that L7 features (retries, header routing, fine-grained policy) need a
waypoint proxy per namespace, deployed only where that is actually wanted. Sidecar
mode gives L7 everywhere by paying for it everywhere.

## Versions

Every version is pinned. Unpinned, a rebuild installs whatever is newest that day,
so two syncs months apart give different clusters with no diff in Git.

| | |
|---|---|
| Gateway API | `v1.6.1` (standard channel) |
| cert-manager | `v1.21.1` |
| Istio | `1.30.3` |
| Karpenter | `1.13.0` (OCI chart) |
| kube-prometheus-stack | `90.0.0`, with Grafana pinned to `12.1.1` |
| Kiali | `2.31.0` |

Grafana is pinned **off** the chart's default, which is the opposite problem. Chart
90.0.0 points at `grafana:13.2.1-distroless`, and that variant ships without the core
datasource plugins — the provisioned Prometheus datasource then has the right URL, a
reachable Service, and no driver behind it, so every query silently returns nothing.
Unpin when the chart moves to a 13.x image that is not distroless.

The one exception to pinning is the node AMI: `al2023@latest` in the `EC2NodeClass`. Patches
then arrive unattended, at the cost of two syncs months apart producing different
nodes with no diff here — the property this table exists to prevent, accepted
because hml is rebuilt from scratch and has no patching pipeline. Production should
pin the alias.

## Adding a component

1. Values or manifests under `components/<name>/`
2. An `Application` under `apps/`, numbered by its wave
3. Commit — Argo CD reconciles the rest

## CI

`.github/workflows/ci.yml` runs on every pull request into `main`, on every push to
it, and daily. No path filters, so each job can be a required check.

| Job | What fails it |
|---|---|
| `validate` | a manifest the Kubernetes or CRD schemas reject (`kubeconform -strict`; a manifest is any file with a top-level `kind`, so Helm values are skipped); a tenant that breaks the admission shape below |
| `lint` | actionlint on the workflows, shellcheck on the scripts |

A tenant (`scripts/ci/check_tenants.py`) must have:

- one Namespace, `app-<name>`, in a file of the same name, labelled
  `istio.io/dataplane-mode: ambient`, and `gateway-access: "true"` when a values file
  sets a route;
- a quota its services fit at `maxReplicas` plus the surge pod. `app-resources` and
  `onboard-app` check the same before they change anything;
- Applications named `app-<name>` or `app-<name>-<service>`, in `argocd`, under
  `project: apps`, deploying to that Namespace, with the resources finalizer and
  automated sync;
- every source from app-gitops; every values file and manifests path present there
  at the source's `targetRevision` — so the application's pull request merges first;
- a manifests path under the tenant's own `apps/<name>/`, not another application's;
- the `releaseName` app-gitops' layout gives the values file (`apps/<app>/values.yaml`
  → `<app>`, `apps/<app>/<svc>/values.yaml` → `<app>-<svc>`), the one its CI renders
  and checks under;
- no Namespace, Application or release another tenant already claims.

The daily run is for app-gitops moving or deleting a file a tenant here still names:
nothing in this repository changes when that happens.

### Pull requests that arrive on their own

| Branch | Opened by | What it changes | Merge |
|---|---|---|---|
| `release/backstage/<tag>` | backstage's `release.yml` (`promote` job), as the `gulinux86-platform-release` App, after each merge there | the Backstage image in `components/backstage/backstage.yaml` | by hand, after review; older ones are closed when a newer one opens |
| tenant and secrets changes | `onboard-app`, `app-secret`, `offboard-app` (Backstage templates) | `tenants/registry/<name>.yaml` | merged by the workflow once the required checks pass |

They come from an App or a token rather than `GITHUB_TOKEN` so that this CI runs on
them like on any other pull request. The `gulinux86-platform-release` App must stay
installed on this repository, and `gulinux86-service-release` must not be: every
service repository holds its key.

Locally (helm, PyYAML and a clone of app-gitops):

```bash
helm template tenants tenants --namespace argocd >/tmp/tenants.yaml
python3 scripts/ci/check_tenants.py ../app-gitops /tmp/tenants.yaml
```

## Phases

Phase 1 is what is here, and it is **proven**: traffic reaches the demo backend
through the ALB, the gateway and the ambient mesh, and the platform tears down
cleanly with all of it running — which it did not, for a while.

Phase 2 is Karpenter, and it is proven too: a pod that does not fit gets a node in
about eleven seconds, an idle node is consolidated away, and the platform still
tears down cleanly with Karpenter nodes running — the teardown asks Karpenter to
drain them while its controller is still alive.

Phase 3 is observability, and it is here: the platform reports on itself and the mesh
is visible.

Phase 4 is application delivery, and it is here: External Secrets, onboarding by
registry file, and releases from a code repository to app-gitops through ci-templates
— proven with `hello-api` up to the app-gitops pull request. Next are the Backstage
template that writes the onboarding files, and Argo Rollouts. One phase proven before the next, so a failure has one plausible cause
instead of five.
