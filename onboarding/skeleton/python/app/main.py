"""__NAME__: created by the platform's onboard-app from its Python skeleton — built and
scanned by ci-templates' service-release, pushed to ECR, pinned in app-gitops,
deployed by Argo CD behind the shared gateway at __PATH__.

What it does is beside the point; how it behaves is what the platform relies on:

  - /healthz answers while the process is alive (liveness);
  - /readyz answers 200 while it should receive traffic and 503 once it is shutting
    down (readiness);
  - on SIGTERM uvicorn stops accepting, finishes in-flight requests within
    SHUTDOWN_TIMEOUT and exits. The chart's preStop sleep runs first, so by then the
    gateway and ztunnel have already stopped sending new requests.
"""

import os
import socket
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Response
from fastapi.openapi.docs import get_swagger_ui_html

# Below the chart's terminationGracePeriodSeconds (30) minus preStopSeconds (10).
SHUTDOWN_TIMEOUT = 15

state = {"ready": False}


@asynccontextmanager
async def lifespan(_: FastAPI):
    state["ready"] = True
    yield
    state["ready"] = False


# FastAPI's own /docs asks for /openapi.json, an absolute path the gateway does not
# route: the service is reached under __PATH__, which the gateway strips. The page
# below asks for "openapi.json", relative, so it works both locally and behind it.
# `servers` is what "Try it out" calls. The schema is also committed as openapi.json, for
# the catalog; a test keeps the two equal.
app = FastAPI(
    title="__NAME__",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    servers=[
        {"url": "__PATH__", "description": "Through the gateway"},
        {"url": "/", "description": "Locally"},
    ],
)


@app.get("/docs", include_in_schema=False)
def docs():
    return get_swagger_ui_html(openapi_url="openapi.json", title="__NAME__")


@app.get("/")
def root():
    return {"service": "__NAME__", "message": "hello from the platform", "pod": socket.gethostname()}


@app.get("/healthz", include_in_schema=False)
def healthz():
    return Response(status_code=200)


@app.get("/readyz", include_in_schema=False)
def readyz():
    if not state["ready"]:
        return Response("shutting down", status_code=503)
    return Response(status_code=200)


if __name__ == "__main__":
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "8080")),
        timeout_graceful_shutdown=SHUTDOWN_TIMEOUT,
        # The gateway's access log already has every request.
        access_log=False,
    )
