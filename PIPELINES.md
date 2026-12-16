# Pipelines

[Português](PIPELINES.pt.md) · English

How the platform's pipelines fit together: which repository runs what, what each one
changes, and how a change reaches the cluster. Every path ends the same way: a pull
request merged into a GitOps repository, which Argo CD syncs. Nothing outside Argo CD
applies to the cluster, except Terraform for the cluster itself.

## The whole picture

```mermaid
flowchart LR
  dev(["Developer"])
  bs["Backstage<br/>templates"]

  subgraph svc["Service repositories<br/>hello-api · orders-api · payments-api"]
    rel["release.yml"]
  end
  subgraph cit["ci-templates"]
    sr["service-release<br/>build · scan · push · promote"]
    aws["aws-terraform-setup<br/>(OIDC credentials)"]
  end
  subgraph bsr["backstage"]
    brel["release.yml<br/>+ promote"]
  end
  subgraph pg["platform-gitops"]
    pgwf["onboard-app · app-env · app-route<br/>app-resources · app-secret<br/>app-rollback · offboard-app"]
    pgci["ci: validate · lint"]
  end
  subgraph ag["app-gitops"]
    agci["ci: validate · diff · lint"]
  end
  subgraph et["eks-terraform"]
    tf["terraform-deploy / destroy<br/>eks-upgrade"]
  end

  ecr[("ECR")]
  argo{{"Argo CD"}}
  eks[["EKS cluster"]]

  dev -- "push to main" --> rel
  rel --> sr
  sr -- "image" --> ecr
  sr -- "release PR<br/>(merged by hand)" --> ag

  dev -- "fills a form" --> bs
  bs -- "workflow_dispatch" --> pgwf
  pgwf -- "PR (auto-merge)" --> ag
  pgwf -- "PR (auto-merge)" --> pg

  dev -- "push to main" --> brel
  brel --> sr
  brel -- "promote PR<br/>(merged by hand)" --> pg

  ag -. "checks" .-> agci
  pg -. "checks" .-> pgci

  pg -- "sync" --> argo
  ag -- "sync" --> argo
  ecr -- "pull" --> eks
  argo -- "applies" --> eks

  tf --> aws
  tf -- "VPC · EKS · Argo CD<br/>root Application" --> eks
  bs -. "watches the rollout" .-> argo
```

| Repository | Pipelines | Trigger | Changes |
|---|---|---|---|
| eks-terraform | `terraform-deploy`, `terraform-destroy`, `eks-upgrade`, `eks-upgrade-pr`; on pull requests `terraform-plan`, `terraform-test`, `security-scan`, `terraform-docs`, `lint` | manual (`workflow_dispatch`) | AWS: network, cluster, add-ons, Argo CD and its root Application |
| platform-gitops | `onboard-app`, `app-env`, `app-route`, `app-resources`, `app-secret`, `app-rollback`, `offboard-app`; `ci` | Backstage templates; `ci` on pull requests, pushes and daily | tenants here, values in app-gitops, through pull requests |
| app-gitops | `ci` (validate, diff, lint) | pull requests and pushes | nothing: it is the gate the other pipelines' pull requests pass |
| ci-templates | `service-release` (reusable), `aws-terraform-setup` (action) | called by the others | nothing by itself |
| hello-api, orders-api, payments-api | `release` → `service-release` | push to main; pull requests build and scan only | an image in ECR, then a release pull request in app-gitops |
| backstage | `release` → `service-release`, then `promote` | push to main | an image in ECR, then a promote pull request in platform-gitops |

## A service release

A merge to a service's `main` ends with the new image running once its release pull
request merges. The services merge it by hand today; `service-release` can merge it
itself (`auto-merge: true`) when its checks pass.

```mermaid
sequenceDiagram
  autonumber
  actor Dev as Developer
  participant Svc as hello-api (release.yml)
  participant SR as ci-templates (service-release)
  participant ECR as ECR
  participant AG as app-gitops
  participant Argo as Argo CD
  participant K8s as Cluster

  Dev->>Svc: merge to main
  Svc->>SR: call the reusable workflow
  SR->>SR: build, then Trivy scan (fixable HIGH/CRITICAL fail)
  SR->>ECR: push apps/hello-api
  SR->>AG: pull request "release(hello-api)" pinning the digest
  Note over SR,AG: an older open release PR is closed as superseded
  AG->>AG: ci: validate · diff · lint
  AG->>AG: merge (by hand, or auto-merge)
  Argo->>AG: sees the new commit on main
  Argo->>K8s: rolling update of the Deployment
  K8s->>ECR: pull the image by digest
```

Backstage follows the same path to ECR, then its `promote` job opens
`fix: roll Backstage to <sha>` in platform-gitops instead. That pull request is
always merged by hand.

## A Backstage template

Every self-service template (Variável de ambiente, Rotas e health checks, Ajustar
recursos, Adicionar segredo, Voltar versão, Novo serviço, Remover serviço) runs the
same three steps, and the task log in Backstage shows each one as it happens.

```mermaid
sequenceDiagram
  autonumber
  actor Dev as Developer
  participant BS as Backstage
  participant WF as platform-gitops workflow
  participant Repo as app-gitops / platform-gitops
  participant Argo as Argo CD
  participant K8s as Cluster

  Dev->>BS: fill the form and create
  BS->>WF: workflow_dispatch with a request_id
  Note over BS,WF: platform:github:dispatch-and-wait finds the run by its request_id
  WF->>Repo: pull request (scripts/workflows/propose.sh)
  BS-->>Dev: log: PR opened, each check, merged, job notices
  Repo->>Repo: required checks, then auto-merge
  BS->>Argo: platform:argocd:wait (refresh, then poll)
  Argo->>K8s: sync
  BS-->>Dev: log: Sync, Health, resources not yet Healthy
  BS-->>Dev: done: links to the run, the PRs and the Argo CD application
```

**Remover serviço** waits for the Application to be gone instead of Healthy.
**Novo serviço** also creates the service's repository from the skeleton, and its
first push starts the service release above.

## The cluster itself

```mermaid
flowchart TB
  pr["pull request in eks-terraform"] --> checks["terraform-plan · terraform-test<br/>security-scan · terraform-docs · lint"]
  checks --> merge["merge to master<br/>(no apply)"]
  merge --> deploy["terraform-deploy (manual)<br/>env + layer"]
  deploy --> gate["gate: test · validate · Trivy"]
  gate --> plan["plan -out tfplan"] --> apply["apply tfplan"]
  apply --> f["foundation<br/>VPC · EKS · nodes · add-ons"]
  f --> w["workload<br/>LB controller · ALB · Argo CD"]
  w --> root["root Application → platform-gitops"]
  root --> rest["everything else is synced by Argo CD"]
```

`terraform-destroy` runs the layers in reverse. `eks-upgrade-pr` bumps the version
pins, and `eks-upgrade` moves a live cluster through the upgrade phase by phase
(eks-terraform's `UPGRADING.md`).

## Where Argo CD reads from

```mermaid
flowchart LR
  root["root Application<br/>(Terraform)"] --> apps["platform-gitops<br/>apps/"]
  apps --> comps["platform components<br/>Istio · Karpenter · monitoring<br/>Backstage · ..."]
  apps --> tenants["tenants chart<br/>(tenants/registry/)"]
  tenants --> ns["Namespace + Application<br/>app-&lt;name&gt;"]
  ns --> values["app-gitops<br/>apps/&lt;name&gt;/values.yaml<br/>+ the service chart"]
```

A tenant's Namespace and Application live in platform-gitops, and its values in
app-gitops: the `apps` project cannot create a Namespace, so a repository that
writes only values can never name a more privileged project.
