Without Docker (Node.js 24):

```bash
npm ci && npm test && npm start
```

Dependencies come from `package-lock.json` (`npm ci`): commit it with every
`npm install`.

The catalog's APIs tab shows `openapi.json`, written by hand: add each new endpoint to
it. A test checks that every `GET` in it answers 200.
