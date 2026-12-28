# __NAME__

[Português](README.pt.md) · English

Created by the platform's `onboard-app` (platform-gitops) from its __LANGUAGE_TITLE__
service skeleton. Owned by `__TEAM__`.

```
push to main ─▶ ci-templates service-release: build ▶ test ▶ scan ▶ push to ECR apps/__NAME__
             ─▶ pull request in app-gitops pinning the digest (apps/__NAME__/values.yaml)
             ─▶ merge ─▶ Argo CD deploys it in app-__NAME__, behind the gateway at __PATH__
```

| Endpoint | |
|---|---|
| `GET /` | `{"service":"__NAME__","message":"…","pod":"<pod name>"}` |
| `GET /healthz` | 200 while the process is alive — liveness |
| `GET /readyz` | 200 while serving, 503 once shutting down — readiness |

## What the platform expects of a service

- **Listens on 8080**, with **`/healthz` and `/readyz`**: the service chart's defaults.
- **A numeric non-root user** (`USER 65532`) and **a read-only root filesystem**.
- **No HIGH or CRITICAL vulnerability with a fix available**: the release scan fails
  before anything is pushed.

## Where it lives on the platform

| | |
|---|---|
| How it runs | `apps/__NAME__/values.yaml` in app-gitops |
| Namespace and Application | `tenants/registry/__NAME__.yaml` in platform-gitops |
| API in the catalog | `openapi.json`, declared in `catalog-info.yaml` |
| Image | ECR `apps/__NAME__`, tag = commit |
| Release secrets | `ECR_PUSH_ROLE_ARN`, `GITOPS_APP_CLIENT_ID`, `GITOPS_APP_PRIVATE_KEY`, set by onboard-app |

## Locally

```bash
docker build -t __NAME__ . && docker run --rm -p 8080:8080 __NAME__
curl localhost:8080/
```

The build runs the tests: a failing test fails the release before anything is pushed.

__LOCAL_EN__
