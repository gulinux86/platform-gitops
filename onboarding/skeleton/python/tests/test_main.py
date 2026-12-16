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
