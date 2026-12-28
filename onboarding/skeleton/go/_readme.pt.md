Sem Docker (Go 1.27):

```bash
go test ./... && go run .
```

A aba APIs do catálogo mostra o `openapi.json`, escrito à mão: inclua nele cada endpoint
novo. Um teste confere se todo `GET` dele responde 200.
