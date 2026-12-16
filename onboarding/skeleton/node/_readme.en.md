Without Docker (Node.js 24):

```bash
npm ci && npm test && npm start
```

Dependencies come from `package-lock.json` (`npm ci`): commit it with every
`npm install`.
