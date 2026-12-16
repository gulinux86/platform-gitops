# Pipelines

Português · [English](PIPELINES.md)

Como os pipelines da plataforma se encaixam: qual repositório roda o quê, o que cada
um muda e como uma mudança chega ao cluster. Todo caminho termina igual: um pull
request mergeado num repositório GitOps, que o Argo CD sincroniza. Nada fora do Argo
CD aplica no cluster, exceto o Terraform para o próprio cluster.

## Visão geral

```mermaid
flowchart LR
  dev(["Desenvolvedor"])
  bs["Backstage<br/>templates"]

  subgraph svc["Repositórios de serviço<br/>hello-api · orders-api · payments-api"]
    rel["release.yml"]
  end
  subgraph cit["ci-templates"]
    sr["service-release<br/>build · scan · push · promote"]
    aws["aws-terraform-setup<br/>(credenciais OIDC)"]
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
  eks[["Cluster EKS"]]

  dev -- "push na main" --> rel
  rel --> sr
  sr -- "imagem" --> ecr
  sr -- "PR de release<br/>(merge manual)" --> ag

  dev -- "preenche um formulário" --> bs
  bs -- "workflow_dispatch" --> pgwf
  pgwf -- "PR (auto-merge)" --> ag
  pgwf -- "PR (auto-merge)" --> pg

  dev -- "push na main" --> brel
  brel --> sr
  brel -- "PR de promote<br/>(merge manual)" --> pg

  ag -. "checks" .-> agci
  pg -. "checks" .-> pgci

  pg -- "sync" --> argo
  ag -- "sync" --> argo
  ecr -- "pull" --> eks
  argo -- "aplica" --> eks

  tf --> aws
  tf -- "VPC · EKS · Argo CD<br/>Application raiz" --> eks
  bs -. "acompanha o rollout" .-> argo
```

| Repositório | Pipelines | Gatilho | Muda |
|---|---|---|---|
| eks-terraform | `terraform-deploy`, `terraform-destroy`, `eks-upgrade`, `eks-upgrade-pr`; em pull requests `terraform-plan`, `terraform-test`, `security-scan`, `terraform-docs`, `lint` | manual (`workflow_dispatch`) | AWS: rede, cluster, add-ons, Argo CD e sua Application raiz |
| platform-gitops | `onboard-app`, `app-env`, `app-route`, `app-resources`, `app-secret`, `app-rollback`, `offboard-app`; `ci` | templates do Backstage; `ci` em pull requests, pushes e diariamente | tenants aqui, values no app-gitops, via pull requests |
| app-gitops | `ci` (validate, diff, lint) | pull requests e pushes | nada: é o portão por onde passam os pull requests dos outros pipelines |
| ci-templates | `service-release` (reutilizável), `aws-terraform-setup` (action) | chamados pelos outros | nada sozinho |
| hello-api, orders-api, payments-api | `release` → `service-release` | push na main; pull requests só fazem build e scan | uma imagem no ECR, depois um pull request de release no app-gitops |
| backstage | `release` → `service-release`, depois `promote` | push na main | uma imagem no ECR, depois um pull request de promote no platform-gitops |

## Release de um serviço

Um merge na `main` de um serviço termina com a nova imagem rodando assim que o pull
request de release é mergeado. Hoje os serviços mergeiam à mão; o `service-release`
pode mergear sozinho (`auto-merge: true`) quando os checks passam.

```mermaid
sequenceDiagram
  autonumber
  actor Dev as Desenvolvedor
  participant Svc as hello-api (release.yml)
  participant SR as ci-templates (service-release)
  participant ECR as ECR
  participant AG as app-gitops
  participant Argo as Argo CD
  participant K8s as Cluster

  Dev->>Svc: merge na main
  Svc->>SR: chama o workflow reutilizável
  SR->>SR: build, depois scan Trivy (HIGH/CRITICAL com correção falham)
  SR->>ECR: push apps/hello-api
  SR->>AG: pull request "release(hello-api)" fixando o digest
  Note over SR,AG: um PR de release antigo ainda aberto é fechado como substituído
  AG->>AG: ci: validate · diff · lint
  AG->>AG: merge (manual, ou auto-merge)
  Argo->>AG: vê o novo commit na main
  Argo->>K8s: rolling update do Deployment
  K8s->>ECR: pull da imagem pelo digest
```

O Backstage segue o mesmo caminho até o ECR; depois o job `promote` abre
`fix: roll Backstage to <sha>` no platform-gitops. Esse pull request é sempre
mergeado à mão.

## Um template do Backstage

Todo template de autoatendimento (Variável de ambiente, Rotas e health checks, Ajustar
recursos, Adicionar segredo, Voltar versão, Novo serviço, Remover serviço) roda os
mesmos três passos, e o log da tarefa no Backstage mostra cada um enquanto acontece.

```mermaid
sequenceDiagram
  autonumber
  actor Dev as Desenvolvedor
  participant BS as Backstage
  participant WF as workflow do platform-gitops
  participant Repo as app-gitops / platform-gitops
  participant Argo as Argo CD
  participant K8s as Cluster

  Dev->>BS: preenche o formulário e cria
  BS->>WF: workflow_dispatch com um request_id
  Note over BS,WF: platform:github:dispatch-and-wait acha o run pelo request_id
  WF->>Repo: pull request (scripts/workflows/propose.sh)
  BS-->>Dev: log: PR aberto, cada check, mergeado, avisos dos jobs
  Repo->>Repo: checks obrigatórios, depois auto-merge
  BS->>Argo: platform:argocd:wait (refresh, depois polling)
  Argo->>K8s: sync
  BS-->>Dev: log: Sync, Health, recursos ainda não Healthy
  BS-->>Dev: fim: links para o run, os PRs e a aplicação no Argo CD
```

**Remover serviço** espera a Application sumir em vez de ficar Healthy.
**Novo serviço** também cria o repositório do serviço a partir do skeleton, e o
primeiro push dele inicia o release de serviço acima.

## O próprio cluster

```mermaid
flowchart TB
  pr["pull request no eks-terraform"] --> checks["terraform-plan · terraform-test<br/>security-scan · terraform-docs · lint"]
  checks --> merge["merge na master<br/>(sem apply)"]
  merge --> deploy["terraform-deploy (manual)<br/>env + layer"]
  deploy --> gate["gate: test · validate · Trivy"]
  gate --> plan["plan -out tfplan"] --> apply["apply tfplan"]
  apply --> f["foundation<br/>VPC · EKS · nós · add-ons"]
  f --> w["workload<br/>LB controller · ALB · Argo CD"]
  w --> root["Application raiz → platform-gitops"]
  root --> rest["todo o resto é sincronizado pelo Argo CD"]
```

`terraform-destroy` roda as camadas na ordem inversa. `eks-upgrade-pr` sobe as
versões fixadas, e `eks-upgrade` leva um cluster vivo pelo upgrade fase a fase
(`UPGRADING.md` do eks-terraform).

## De onde o Argo CD lê

```mermaid
flowchart LR
  root["Application raiz<br/>(Terraform)"] --> apps["platform-gitops<br/>apps/"]
  apps --> comps["componentes da plataforma<br/>Istio · Karpenter · monitoring<br/>Backstage · ..."]
  apps --> tenants["chart de tenants<br/>(tenants/registry/)"]
  tenants --> ns["Namespace + Application<br/>app-&lt;nome&gt;"]
  ns --> values["app-gitops<br/>apps/&lt;nome&gt;/values.yaml<br/>+ o chart de serviço"]
```

O Namespace e a Application de um tenant ficam no platform-gitops, e os values no
app-gitops: o projeto `apps` não pode criar Namespace, então um repositório que só
escreve values nunca consegue nomear um projeto mais privilegiado.
