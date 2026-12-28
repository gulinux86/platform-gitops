Sem Docker (Python 3.13):

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest && python -m app.main
```

A documentação interativa da API (FastAPI) fica em `/docs`: http://localhost:8080/docs
localmente, `__PATH__/docs` pelo gateway. Uma dependência nova entra no
`requirements.txt`, fixada, junto com as dela (`pip freeze` num virtualenv novo lista).

A aba APIs do catálogo mostra o `openapi.json`. Gere de novo depois de mudar um endpoint;
um teste falha enquanto ele estiver desatualizado:

```bash
python -c 'import json; from app.main import app; print(json.dumps(app.openapi(), indent=2))' > openapi.json
```
