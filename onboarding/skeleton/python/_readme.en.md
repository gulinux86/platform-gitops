Without Docker (Python 3.13):

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest && python -m app.main
```

FastAPI's interactive API docs are at `/docs`: http://localhost:8080/docs locally,
`__PATH__/docs` through the gateway. A new dependency goes in `requirements.txt`, pinned,
with its own dependencies (`pip freeze` from a fresh virtualenv lists them).

The catalog's APIs tab shows `openapi.json`. Regenerate it after changing an endpoint; a
test fails while it is out of date:

```bash
python -c 'import json; from app.main import app; print(json.dumps(app.openapi(), indent=2))' > openapi.json
```
