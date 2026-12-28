Without Docker (Go 1.27):

```bash
go test ./... && go run .
```

The catalog's APIs tab shows `openapi.json`, written by hand: add each new endpoint to
it. A test checks that every `GET` in it answers 200.
