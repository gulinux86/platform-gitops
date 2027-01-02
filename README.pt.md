# platform-gitops

Português · [English](README.md)

Tudo o que **estende o cluster**, entregue pelo Argo CD. Aplicações e microsserviços
ficam num repositório separado, com privilégios diferentes — veja
[Fronteira](#fronteira).

O próprio cluster, o Argo CD e a infraestrutura do lado da AWS vêm do
[`eks-terraform`](https://github.com/gulinux86/eks-terraform).

Como os pipelines de todos os repositórios se encaixam, com diagramas: [Pipelines](PIPELINES.pt.md).

## Três regras

**1. Nada de `kind: Secret` neste repositório.** O `data` de um Secret é base64, não
criptografia — qualquer um decodifica num comando, e este repositório é público.
Segredos de verdade vão para o AWS Secrets Manager e são referenciados com um
`ExternalSecret`, então o Git guarda o ponteiro e nunca o valor. O External Secrets
Operator (`components/external-secrets/`) lê `apps/*` com uma identidade (EKS Pod
Identity, vinculada no eks-terraform) por um único `ClusterSecretStore`, `aws`, então
admitir uma aplicação nunca exige Terraform. O que impede uma aplicação de ler os
segredos de outra é uma admission policy (`components/policies/tenant-secrets.yaml`):
em `app-<name>`, um `ExternalSecret` só pode nomear chaves sob `apps/<name>/`, e
`SecretStore`s, `PushSecret`s e geradores — que agiriam com as credenciais do operador
— são recusados.
Os segredos dos próprios componentes da plataforma (Backstage) ficam sob
`platform/*`, servidos por um segundo store, `aws-platform`, que só namespaces com o
label `platform/platform-secrets: "true"` podem usar — um label que nenhum namespace
de tenant pode ter.

**2. Nada aqui cria um recurso AWS.** Nada de `type: LoadBalancer`, nada de
`kind: Ingress`. Um recurso que um controller cria a partir de um manifesto nunca
entra no state do Terraform, então nada consegue destruí-lo em ordem — veja
[De onde vem o tráfego](#de-onde-vem-o-trafego) para os quatro teardowns com falha que
estabeleceram isso.

**3. Tudo o que é instalado aqui é plataforma.** Se um time é dono e publica, pertence
ao repositório de aplicações.

## Fronteira

A separação é garantida por `AppProject`s do Argo CD, que ficam no Terraform e não
aqui — uma fronteira de permissão guardada no repositório que ela governa pode ser
alargada por qualquer um que consiga commitar nele.

| | projeto `platform` | projeto `apps` |
|---|---|---|
| Origem | este repositório | o repositório de aplicações |
| Recursos de cluster (CRDs, ClusterRole, Namespace) | permitidos | **negados** |
| ResourceQuota, LimitRange, NetworkPolicy, Role, RoleBinding | permitidos | **negados** |
| Namespaces de destino | qualquer um | o prefixo `app-*` |

Assim, um manifesto no repositório de aplicações não consegue instalar um CRD, se dar
um ClusterRoleBinding ou sair do próprio namespace. O Argo CD recusa antes de aplicar.

## Estrutura

```
apps/          uma Application por componente — o "onde e em que ordem"
components/    valores de charts e manifestos — o "o quê"
tenants/       um chart que admite aplicações — veja Onboarding de uma aplicação
onboarding/    os skeletons de onde parte o repositório de um serviço novo (onboard-app)
```

Separá-los faz com que mudar a versão de um chart toque um arquivo e nunca a
orquestração.

## Onboarding de uma aplicação

Uma aplicação são dois arquivos, um por repositório, criados uma vez. Sem Terraform,
sem ID de conta AWS, sem mudança no Argo CD.

| Repositório | Arquivo | Guarda |
|---|---|---|
| [`app-gitops`](https://github.com/gulinux86/app-gitops) | `apps/<name>/values.yaml` | como ela roda: imagem, porta, rota, recursos, segredos |
| este | `tenants/registry/<name>.yaml` | o que ela pode fazer: namespace, mesh, gateway, segredos, a Application dela |

**Ordem:** primeiro o app-gitops — a CI deste repositório confere se o arquivo de
valores existe lá. Depois, o repositório de código da aplicação publica pelo
[`service-release`](https://github.com/gulinux86/ci-templates#service-release) do
ci-templates: todo push na `main` dele faz build, scan, envia ao ECR e abre um pull
request no app-gitops mudando só `image:`. Nada aqui muda num release.

Referência: [`hello-api`](https://github.com/gulinux86/hello-api)
(`tenants/registry/hello-api.yaml`, `app-gitops/apps/hello-api/`).

### Automatizado: `onboard-app`

`.github/workflows/onboard-app.yml` faz tudo isso a partir dos inputs — nome,
time, linguagem, rota (padrão `/<name>`), CPU e memória (opcionais), segredos — e é o
que o Backstage chama:

1. cria `<owner>/<name>` a partir de `onboarding/skeleton/` e define os segredos de
   release dele. `common/` (entrada no catálogo, docs, workflow de release) mais o
   código de uma linguagem: `go/` (o hello-api, parametrizado), `python/` (FastAPI)
   ou `node/` (Express). Todos seguem o mesmo contrato — porta 8080, `/healthz`,
   `/readyz` passando a 503 ao desligar, SIGTERM gracioso, usuário não-root numérico,
   root filesystem read-only, testes rodados pelo build da imagem, imagens base
   fixadas por digest. Sem memória informada, Python e Node.js recebem 128Mi nos values
   e Go fica com os 64Mi do chart;
2. o push dispara o primeiro release: build, scan, push para o ECR. Como ainda não
   houve onboarding, o `service-release` para aí e deixa a imagem como artefato;
3. abre `apps/<name>/values.yaml` no app-gitops com essa imagem, espera os checks
   obrigatórios e faz o merge;
4. abre `tenants/registry/<name>.yaml` aqui, do mesmo jeito; o Argo CD faz o deploy de
   `app-<name>`.

```bash
gh workflow run onboard-app.yml -R gulinux86/platform-gitops -f name=orders -f team=platform
```

Rodar de novo retoma de onde parou: um repositório com o tópico `platform-onboarded` é
dele mesmo. Credenciais, todas no environment `onboarding`, que só faz deploy a
partir da `main`: `ONBOARD_TOKEN`, um token fine-grained que consegue criar repositórios
(um GitHub App não consegue, numa conta pessoal), e os três segredos de release que ele
copia para o repositório novo. O token precisa de todos os repositórios, com leitura e
escrita em Actions, Administration, Contents, Pull requests, Secrets e Workflows.

### `tenants/registry/<name>.yaml`

```yaml
name: orders          # obrigatório; o arquivo precisa ser orders.yaml
team: checkout        # obrigatório
gateway: true         # as rotas se ligam ao gateway compartilhado
secrets: true         # pode ler apps/orders/* no Secrets Manager
manifests: false      # sincroniza também apps/orders/manifests/
# services: [api, worker]
# revision: main
# quota: {cpu: "8", memory: 16Gi, pods: 60}
```

| Chave | Padrão | Efeito |
|---|---|---|
| `name` | — | Namespace e Application `app-<name>`; valores em `apps/<name>/`. Minúsculas, dígitos, hífens. |
| `team` | — | Label `platform/team` no Namespace. |
| `gateway` | `false` | Label `gateway-access: "true"`: o gateway compartilhado aceita os HTTPRoutes dele. Obrigatório quando um arquivo de valores define `route:`. |
| `secrets` | `false` | Label `platform/secrets: "true"`: o `ClusterSecretStore` `aws` atende o namespace, limitado a `apps/<name>/*` por `components/policies/tenant-secrets.yaml`. |
| `manifests` | `false` | Sincroniza também `apps/<name>/manifests/` (YAML simples que não é um serviço). |
| `services` | — | Uma Application por serviço, `app-<name>-<svc>`, de `apps/<name>/<svc>/values.yaml`, todas em `app-<name>`. Sem isso: um serviço, `apps/<name>/values.yaml`. |
| `revision` | `main` | Revisão do app-gitops a seguir (padrão em `tenants/values.yaml`). |
| `quota` | 4 CPU, 8Gi, 30 pods | O que o namespace inteiro pode pedir; informe só as chaves que mudam. A CI recusa um tenant cujos serviços não cabem em `maxReplicas` mais um pod de surge. |

Qualquer outra chave faz o render falhar. Todo namespace entra no mesh ambient,
aplica o Pod Security `restricted` e não aceita Service LoadBalancer nem NodePort.

O Namespace e a Application ficam aqui, não no app-gitops, de propósito: o projeto
`apps` não pode criar um Namespace, e uma Application nomeia o próprio projeto — um
repositório que pudesse escrever uma poderia nomear `platform`.

### Mudanças por autoatendimento

Mais workflows, cada um atrás de um template do Backstage, cada um um pull request
mergeado quando os checks obrigatórios passam:

| Workflow | Template | Muda |
|---|---|---|
| `app-resources.yml` | Ajustar recursos | `resources` e `autoscaling` em `apps/<name>/values.yaml` (app-gitops) |
| `app-secret.yml` | Adicionar segredo | `secrets: true` no registry, depois uma entrada em `secrets:` nos valores. O valor é criado antes no Secrets Manager (`apps/<name>/<key>`), nunca passado como input |
| `app-env.yml` | Variável de ambiente | uma entrada em `env:` nos valores, definida ou removida. Configuração simples — o valor fica no Git; um nome que já está em `secrets:` é recusado |
| `app-rollback.yml` | Voltar versão | `image:` nos valores, de volta a uma imagem que o arquivo fixava antes (o histórico dele no Git). Vale até o próximo release do serviço |
| `app-route.yml` | Rotas e health checks | `route.path`, `route.additionalPaths`, `port`, `readiness`, `liveness`. Um caminho que outro serviço já usa é recusado |
| `offboard-app.yml` | Remover serviço | o inverso do `onboard-app`: o tenant aqui, depois `apps/<name>/` no app-gitops, depois o repositório arquivado (padrão), apagado ou mantido. Imagens no ECR e valores no Secrets Manager ficam |

Todos aceitam um input `request_id` e o colocam no run-name: é assim que a action
`platform:github:dispatch-and-wait` do Backstage encontra a execução que disparou e a
acompanha. A lógica de pull request compartilhada entre eles é
`scripts/workflows/propose.sh`.

## Sync waves

O Argo CD não deduz ordem. Um CRD e uma instância dele aplicados juntos são uma corrida,
e a instância costuma perder. A anotação `argocd.argoproj.io/sync-wave` torna a ordem
explícita:

| Wave | Componente | Por que aqui |
|---|---|---|
| 0 | CRDs da Gateway API | `Gateway` e `HTTPRoute` são instâncias deles |
| 0 | Admission policies | Embutidas no API server; precisam existir antes de a wave 11 admitir qualquer workload |
| 1 | cert-manager | Pré-requisito do operador ADOT e de TLS emitido |
| 1 | External Secrets Operator | Transforma entradas do Secrets Manager em Secrets; antes de tudo o que consome um |
| 2 | ClusterSecretStore `aws` | Uma instância dos CRDs da wave 1; antes de os tenants da wave 11 o usarem |
| 2 | istio-base | Os CRDs e cluster roles do Istio |
| 3 | istiod | Control plane, `profile: ambient` |
| 4 | istio-cni | Redirecionamento no nó — o ambient não tem sidecar para interceptar |
| 5 | ztunnel | O proxy por nó que substitui os sidecars |
| 6 | Gateway de exemplo | Prova o caminho de ponta a ponta; apague quando existirem rotas reais |
| 7 | Karpenter | Provisiona nós para pods que não cabem |
| 8 | EC2NodeClass + NodePool | Instâncias dos CRDs da wave 7, então vêm depois |
| 9 | kube-prometheus-stack | A plataforma começa a reportar sobre si mesma |
| 10 | Kiali | Lê o Prometheus, então vem depois |
| 11 | `tenants` | Onboarding de aplicações a partir de `tenants/`; os pods delas precisam do NodePool da wave 8 e do gateway da wave 6 |

## De onde vem o tráfego

Nada neste repositório cria um recurso AWS, e isso é uma regra, não uma coincidência.

O `Gateway` em `components/examples/` define o Service gerado como `ClusterIP`. O
padrão do Istio é `LoadBalancer`, e o AWS Load Balancer Controller responde a um
Service LoadBalancer criando um network load balancer — um que o Terraform nunca
registra, cujas interfaces então prendem as subnets privadas, e cujas subnets prendem a
VPC. Quatro `terraform destroy` seguidos falharam exatamente assim antes de isso mudar.

O load balancer agora fica no
[`eks-terraform`](https://github.com/gulinux86/eks-terraform)
(`workload/modules/platform-ingress`) e chega a estes pods por um `TargetGroupBinding`
que o Terraform aplica. Então a borda continua sendo um load balancer AWS; ela só
pertence à camada que também consegue destruí-lo.

```
aqui (Argo CD)                    eks-terraform (Terraform)
──────────────                    ─────────────────────────
Gateway                           aws_lb  (ALB interno)
   │ istiod                       aws_lb_target_group
   ▼                              aws_lb_listener
Service: ClusterIP  ◀──registra──  TargetGroupBinding
Deployment (pods do gateway)
```

O `ClusterIP` é forçado por `spec.infrastructure.parametersRef` apontando para um
ConfigMap com um strategic merge patch — o caminho de customização documentado do
Istio para a Gateway API. A anotação `networking.istio.io/service-type` é muito citada
e seria mais curta, mas não aparece na referência de anotações do Istio, e uma garantia
de teardown não deveria depender de comportamento não documentado.

É isso que a regra 2 protege. A outra metade: **uma borda nova é uma mudança de
Terraform**, não um manifesto. Para um gateway compartilhado, essa é a troca
pretendida; seria a errada para uma plataforma que desse a cada time a própria borda.

O ConfigMap precisa ficar no namespace do `Gateway`. O Istio ignora *em silêncio* um
`parametersRef` apontando para fora dele, e o Service volta a ser `LoadBalancer`.

## Disponibilidade durante a troca de nós

Todo nó é substituído num upgrade do EKS, e toda requisição atravessa os mesmos poucos
componentes na entrada: o ALB, os pods do gateway, o istiod (que emite o certificado de
que o ztunnel de um pod novo precisa antes de conectar) e o CoreDNS. Uma aplicação com
três réplicas e um PDB é tão disponível quanto o menos protegido deles. Então cada um
roda **pelo menos duas réplicas, espalhadas obrigatoriamente entre nós e
preferencialmente entre zonas, sob um PDB que permite uma fora**:

| Componente | Onde está definido |
|---|---|
| Gateway | `components/examples/gateway.yaml` — patches de `deployment`, `horizontalPodAutoscaler` (2–4) e `podDisruptionBudget` no ConfigMap |
| istiod | `components/istio/istiod.yaml` — HPA 2–4 (`autoscaleMin`/`autoscaleMax`); o chart só gera o PDB acima de um |
| Karpenter | `components/karpenter/values.yaml` — `replicas: 2`; o chart acrescenta a anti-affinity obrigatória, um spread por zona e o PDB. Sem HPA: um singleton com eleição de líder |
| CoreDNS, AWS Load Balancer Controller | `eks-terraform` — configuração do add-on do EKS e valores do chart do controller |

O gateway e o istiod também escalam por CPU, e reduzem um pod por minuto depois de
cinco minutos calmos: um pod do gateway removido dorme 40s enquanto o ALB o
desregistra, e uma réplica do istiod removida manda todo proxy que atendia para as
outras, num push completo. O spread por zona é `ScheduleAnyway` de propósito — um
obrigatório deixaria os substitutos Pending justamente na queda de zona para a qual
ele existe, já que os nós da zona perdida ainda contam como domínio até serem apagados.
Os dois PDBs usam `unhealthyPodEvictionPolicy: AlwaysAllow`, então um pod que não está
Ready nunca bloqueia um drain.

O gateway tem também três coisas que dizem respeito ao ALB, não ao Kubernetes:

- um readiness gate (o label `elbv2.k8s.aws/pod-readiness-gate-inject` do namespace),
  para que um pod novo só fique Ready quando o ALB vê o target saudável;
- um `preStop` com sleep de 40 segundos (grace period 60), para que um pod terminando
  continue atendendo até o ALB desregistrá-lo — mesmo quando o Load Balancer Controller
  está trocando de líder, o que levou 21s uma vez;
- uma node affinity para os nós do Karpenter, para que ele nunca seja drenado junto com
  o controller que o desregistra. O controller roda no node group de sistema; um pod do
  gateway lá foi drenado no mesmo momento que o líder do controller no segundo ensaio
  de 1.35 → 1.36, e três requisições chegaram a um pod parado. Nos nós do Karpenter, o
  gateway muda na última fase do upgrade, depois que os nós de sistema se
  estabilizaram.

O `eks-upgrade` no `eks-terraform` se recusa a começar enquanto qualquer um deles não
atender — menos de duas réplicas Ready, todas num nó, nenhum PDB permitindo uma
disrupção, ou um pod do gateway sem o readiness gate. Dois desses são o que a ordem de
bootstrap de um cluster *novo* deixa para trás, não uma configuração errada aqui:
réplicas posicionadas quando só um nó tinha se registrado (um topology spread nunca
move um pod já posicionado), e pods do gateway criados antes do TargetGroupBinding que
injeta o gate deles. O upgrade reinicia só esses Deployments antes de começar. Depois
testa este caminho pelo ALB durante toda a execução: o primeiro ensaio de 1.35 → 1.36
com estas configurações atendeu 6.826 requisições sem nenhuma falha; o segundo, 7.676
com três falhas, que é o que a affinity e o sleep mais longo acima corrigem — a
execução depois deles atendeu 7.113 sem nenhuma falha.

Mude qualquer uma das configurações acima e o próximo upgrade avisará antes de tocar no
cluster — a lista que ele confere é `CRITICAL` em `scripts/eks-upgrade.sh`.

### O mesmo piso para as aplicações

As aplicações recebem isso do `charts/service` no `app-gitops`: um HPA (3–6), um PDB,
um spread obrigatório por hostname e um preferencial por zona. O API server impõe as
partes que cabem num objeto por uma `ValidatingAdmissionPolicy`
(`components/policies/workload-resilience.yaml`): todo Deployment e StatefulSet num
namespace `app-*` precisa do spread por hostname com `DoNotSchedule`, de um spread por
zona e de requests de CPU e memória em todo container. Isso pega o que o chart não
pega — manifestos simples, um chart de terceiros, um `kubectl apply` manual.

O número de réplicas e o PDB não estão nela: um Deployment com autoscaling chega ao API
server com `replicas` no padrão 1, e se um PDB cobre um workload é uma pergunta sobre
outro objeto. O schema do chart e o `eks-upgrade` cuidam disso.

Um workload que não é um serviço fica de fora com a anotação
`platform/resilience-exempt: "<por quê>"`; um motivo vazio não conta.

## Capacidade

Os nós chegam quando os pods precisam deles. Um `NodePool` diz o que pode ser
provisionado e quanto; um `EC2NodeClass` diz do que um nó é feito. Os dois referenciam a
AWS por nome ou por tag — nunca por ARN — pelo mesmo motivo de o controller usar Pod
Identity: este repositório é público.

Quatro coisas sobre esse par valem saber antes de mudá-lo.

**A lista de instâncias é explícita, e esse não é o conselho geral.** A AWS recomenda
amplitude: quanto mais tipos o Karpenter puder usar, melhor o EC2 otimiza, e maior o
pool de onde o Spot tira. Esta conta está no **AWS Free Plan**, onde tudo o que não é
elegível ao free tier é recusado de cara — expresso como categorias, o `CreateFleet`
inteiro falha com `InvalidParameterCombination`. Dois tipos passam por esse filtro com
memória suficiente para serem úteis. Apague a lista e volte às categorias no dia em
que a conta sair do Free Plan.

**`karpenter.sh/` é um prefixo de tag reservado.** Chaves sob ele são descartadas de
`spec.tags` em silêncio — sem erro, sem aviso, sem evento, enquanto uma tag própria ao
lado é aplicada normalmente. Os seletores acima usam `karpenter.sh/discovery` e estão
corretos: eles casam com uma tag que o Terraform pôs *nas subnets e nos security
groups*, o que é diferente de taguear uma instância.

**A consolidação restringe os workloads, não só os nós.** O Karpenter empacota por
*requests*, então um pod que estoura acima do request de memória pode cair num nó que
não o comporta. Defina `requests` igual a `limits` para recursos que não são CPU em
tudo o que roda aqui.

**Um drain tem prazo.** A expiração (`expireAfter: 24h`) é forçada no Karpenter v1: o
nó é cordonado não importa o que os pods digam, e sem `terminationGracePeriod` um pod
cujo PDB nunca permite um eviction o manteria drenando para sempre — o drift também,
o que travaria a última fase do eks-upgrade. Depois de 30 minutos, os pods que restam
são apagados, com PDB ou não. Um workload que não pode arcar com isso precisa de duas
réplicas, não de um PDB mais rígido.

## Observabilidade

Prometheus, Grafana e Kiali, no cluster e não na AWS. O motivo é o Kiali: ele lê a
telemetria do Istio do Prometheus, e o mesh era justamente o que estava invisível — o
ambient não tem sidecar para inspecionar, então até isto existir o mesh só era
evidenciado por requisições dando certo.

**Três coisas que o chart traz não são instaladas, de propósito.** O Alertmanager não
tem destino aqui — sem Slack, sem PagerDuty, sem plantão — e, sem configuração, faria
os alertas parecerem presentes quando uma falha não chegaria a ninguém. As regras de
etcd, scheduler, controller-manager e kube-proxy vão junto, com os scrape targets
delas: o EKS gerencia esses componentes e não os expõe, então seriam targets
permanentemente fora do ar disparando alertas com os quais ninguém pode fazer nada.

**A retenção é de horas e não há volume.** Este ambiente é destruído entre as sessões,
então as métricas não sobrevivem a um teardown. Isso também é boa parte do que deixa o
Prometheus leve o bastante para caber ao lado de todo o resto em dois nós.

### As métricas L7 vêm do gateway

Este é o detalhe do ambient que importa para qualquer coisa adicionada aqui:

```
ztunnel   L4   istio_tcp_* — conexões, bytes.  Sem status codes.
gateway   L7   istio_requests_total — de onde o Kiali tira o grafo
waypoint  L7   o mesmo, para tráfego entre pods — não implantado
```

Com só o istiod e o ztunnel coletados, `istio_requests_total` não existia e o Kiali
não tinha o que desenhar. O pod do gateway é coletado em `:15020` por esse motivo.

O detalhe das requisições entre pods precisa de um waypoint por namespace — o custo de
L7 descrito abaixo. Sem um, o Kiali mostra conexões TCP entre workloads em vez de
requisições.

### O Kiali precisa de tráfego

O grafo vem de contadores que só se movem enquanto há requisições. Um cluster quieto
mostra uma topologia vazia, o que parece problema no mesh e não é. Gere tráfego pelo
gateway antes de abri-lo.

## Por que ambient e não sidecars

O ambient move o mTLS e a autorização L4 para um pod `ztunnel` por nó, em vez de
acrescentar um container de proxy a todo pod de aplicação. Num cluster de dois nós são
dois pods em vez de um por workload — e pods, não CPU, são a restrição que pesa aqui:
o VPC CNI limita cada nó pela capacidade de ENIs.

O custo é que recursos L7 (retries, roteamento por header, políticas finas) precisam de
um waypoint proxy por namespace, implantado só onde isso é de fato desejado. O modo
sidecar dá L7 em todo lugar pagando por ele em todo lugar.

## Versões

Toda versão é fixada. Sem isso, uma reconstrução instala o que for mais novo naquele
dia, e dois syncs com meses de diferença geram clusters diferentes sem diff no Git.

| | |
|---|---|
| Gateway API | `v1.6.1` (canal standard) |
| cert-manager | `v1.21.1` |
| Istio | `1.30.3` |
| Karpenter | `1.13.0` (chart OCI) |
| kube-prometheus-stack | `90.0.0`, com o Grafana fixado em `12.1.1` |
| Kiali | `2.31.0` |

O Grafana é fixado **fora** do padrão do chart, que é o problema oposto. O chart 90.0.0
aponta para `grafana:13.2.1-distroless`, e essa variante vem sem os plugins de
datasource básicos — o datasource do Prometheus provisionado fica com a URL certa, um
Service acessível e nenhum driver por trás, então toda consulta volta vazia em
silêncio. Tire a fixação quando o chart passar para uma imagem 13.x que não seja
distroless.

A única exceção à fixação é a AMI dos nós: `al2023@latest` no `EC2NodeClass`. Os
patches chegam sem intervenção, ao custo de dois syncs com meses de diferença gerarem
nós diferentes sem diff aqui — a propriedade que esta tabela existe para evitar,
aceita porque o hml é reconstruído do zero e não tem pipeline de patching. Produção
deveria fixar o alias.

## Adicionando um componente

1. Valores ou manifestos em `components/<name>/`
2. Uma `Application` em `apps/`, numerada pela wave
3. Commit — o Argo CD reconcilia o resto

## CI

`.github/workflows/ci.yml` roda em todo pull request para a `main`, em todo push nela e
diariamente. Sem filtro de caminhos, para que cada job possa ser um check obrigatório.

| Job | O que o faz falhar |
|---|---|
| `validate` | um manifesto que os schemas do Kubernetes ou dos CRDs recusam (`kubeconform -strict`; um manifesto é qualquer arquivo com `kind` no topo, então os valores de Helm são ignorados); um tenant que quebra o formato de admissão abaixo |
| `lint` | actionlint nos workflows, shellcheck nos scripts |

Um tenant (`scripts/ci/check_tenants.py`) precisa ter:

- um Namespace, `app-<name>`, num arquivo de mesmo nome, com o label
  `istio.io/dataplane-mode: ambient`, e `gateway-access: "true"` quando um arquivo de
  valores define uma rota;
- uma quota em que seus serviços cabem em `maxReplicas` mais o pod de surge. O
  `app-resources` e o `onboard-app` conferem o mesmo antes de mudar qualquer coisa;
- Applications chamadas `app-<name>` ou `app-<name>-<service>`, em `argocd`, sob
  `project: apps`, fazendo deploy naquele Namespace, com o resources finalizer e sync
  automático;
- toda origem vinda do app-gitops; todo arquivo de valores e caminho de manifestos
  presente lá no `targetRevision` da origem — então o pull request da aplicação é
  mergeado primeiro;
- um caminho de manifestos sob o próprio `apps/<name>/` do tenant, não o de outra
  aplicação;
- o `releaseName` que a estrutura do app-gitops dá ao arquivo de valores
  (`apps/<app>/values.yaml` → `<app>`, `apps/<app>/<svc>/values.yaml` → `<app>-<svc>`),
  o mesmo com que a CI de lá renderiza e confere;
- nenhum Namespace, Application ou release que outro tenant já reivindica.

A execução diária existe para o caso de o app-gitops mover ou apagar um arquivo que um
tenant daqui ainda nomeia: nada neste repositório muda quando isso acontece.

### Pull requests que chegam sozinhos

| Branch | Aberto por | O que muda | Merge |
|---|---|---|---|
| `release/backstage/<tag>` | o `release.yml` do backstage (job `promote`), como o App `gulinux86-platform-release`, depois de cada merge lá | a imagem do Backstage em `components/backstage/backstage.yaml` | à mão, depois de revisar; os mais antigos são fechados quando um mais novo abre |
| mudanças de tenant e de segredos | `onboard-app`, `app-secret`, `offboard-app` (templates do Backstage) | `tenants/registry/<name>.yaml` | mergeados pelo workflow quando os checks obrigatórios passam |

Eles vêm de um App ou de um token, não do `GITHUB_TOKEN`, para que esta CI rode neles
como em qualquer outro pull request. O App `gulinux86-platform-release` precisa
continuar instalado neste repositório, e o `gulinux86-service-release` não pode estar:
todo repositório de serviço tem a chave dele.

Localmente (helm, PyYAML e um clone do app-gitops):

```bash
helm template tenants tenants --namespace argocd >/tmp/tenants.yaml
python3 scripts/ci/check_tenants.py ../app-gitops /tmp/tenants.yaml
```

## Fases

A fase 1 é o que está aqui, e está **comprovada**: o tráfego chega ao backend de
demonstração pelo ALB, pelo gateway e pelo mesh ambient, e a plataforma é destruída
limpa com tudo isso rodando — o que, por um tempo, não acontecia.

A fase 2 é o Karpenter, e também está comprovada: um pod que não cabe ganha um nó em
cerca de onze segundos, um nó ocioso é consolidado, e a plataforma ainda é destruída
limpa com nós do Karpenter rodando — o teardown pede ao Karpenter que os drene enquanto
o controller dele ainda está vivo.

A fase 3 é a observabilidade, e está aqui: a plataforma reporta sobre si mesma e o mesh
está visível.

A fase 4 é a entrega de aplicações, e está aqui: External Secrets, onboarding por
arquivo de registry, e releases de um repositório de código para o app-gitops pelo
ci-templates — comprovado com o `hello-api` até o pull request no app-gitops. Os
próximos são o template do Backstage que escreve os arquivos de onboarding e o Argo
Rollouts. Uma fase comprovada antes da seguinte, para que uma falha tenha uma causa
plausível em vez de cinco.
