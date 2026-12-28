Sem Docker (Node.js 24):

```bash
npm ci && npm test && npm start
```

As dependências vêm do `package-lock.json` (`npm ci`): faça commit dele a cada
`npm install`.

A aba APIs do catálogo mostra o `openapi.json`, escrito à mão: inclua nele cada endpoint
novo. Um teste confere se todo `GET` dele responde 200.
