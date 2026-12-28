import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app, state


def test_endpoints():
    # As a context manager the client runs the lifespan: ready, as when serving.
    with TestClient(app) as client:
        assert client.get("/").json()["service"] == "__NAME__"
        assert client.get("/healthz").status_code == 200
        assert client.get("/readyz").status_code == 200
        assert client.get("/docs").status_code == 200
        assert client.get("/nope").status_code == 404


def test_not_ready_while_shutting_down():
    state["ready"] = False
    assert TestClient(app).get("/readyz").status_code == 503


def test_openapi_json_is_current():
    # The catalog (Backstage) shows openapi.json: README has the command to regenerate it.
    committed = json.loads((Path(__file__).parent.parent / "openapi.json").read_text())
    assert committed == app.openapi(), "openapi.json is out of date: regenerate it (README)"
