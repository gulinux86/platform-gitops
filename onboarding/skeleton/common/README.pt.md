# __NAME__

Português · [English](README.md)

Criado pelo `onboard-app` da plataforma (platform-gitops) a partir do skeleton de
serviço __LANGUAGE_TITLE__. Time dono: `__TEAM__`.

```
push na main ─▶ ci-templates service-release: build ▶ test ▶ scan ▶ push para o ECR apps/__NAME__
             ─▶ pull request no app-gitops fixando o digest (apps/__NAME__/values.yaml)
             ─▶ merge ─▶ o Argo CD faz o deploy em app-__NAME__, atrás do gateway em __PATH__
```

| Endpoint | |
|---|---|
| `GET /` | `{"service":"__NAME__","message":"…","pod":"<nome do pod>"}` |
| `GET /healthz` | 200 enquanto o processo está vivo — liveness |
| `GET /readyz` | 200 enquanto atende, 503 depois que começa a desligar — readiness |

## O que a plataforma espera de um serviço

- **Escutar na porta 8080**, com **`/healthz` e `/readyz`**: os padrões do chart service.
- **Um usuário numérico, não root** (`USER 65532`) e **sistema de arquivos raiz
  somente leitura**.
- **Nenhuma vulnerabilidade HIGH ou CRITICAL com correção disponível**: o scan do
  release falha antes de qualquer push.

## Onde ele fica na plataforma

| | |
|---|---|
| Como ele roda | `apps/__NAME__/values.yaml` no app-gitops |
| Namespace e Application | `tenants/registry/__NAME__.yaml` no platform-gitops |
| API no catálogo | `openapi.json`, declarado no `catalog-info.yaml` |
| Imagem | ECR `apps/__NAME__`, tag = commit |
| Segredos do release | `ECR_PUSH_ROLE_ARN`, `GITOPS_APP_CLIENT_ID`, `GITOPS_APP_PRIVATE_KEY`, definidos pelo onboard-app |

## Localmente

```bash
docker build -t __NAME__ . && docker run --rm -p 8080:8080 __NAME__
curl localhost:8080/
```

O build roda os testes: um teste falhando faz o release falhar antes de qualquer push.

__LOCAL_PT__
