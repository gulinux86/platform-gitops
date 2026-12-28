import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { createApp } from '../src/app.js';

async function withServer(state, fn) {
  const server = createApp(state).listen(0);
  await new Promise((resolve) => server.once('listening', resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  try {
    await fn(base);
  } finally {
    server.close();
  }
}

test('endpoints', () =>
  withServer({ ready: true }, async (base) => {
    const root = await fetch(`${base}/`);
    assert.equal(root.status, 200);
    assert.equal((await root.json()).service, '__NAME__');
    assert.equal((await fetch(`${base}/healthz`)).status, 200);
    assert.equal((await fetch(`${base}/readyz`)).status, 200);
    assert.equal((await fetch(`${base}/nope`)).status, 404);
  }));

test('not ready while shutting down', () =>
  withServer({ ready: false }, async (base) => {
    assert.equal((await fetch(`${base}/readyz`)).status, 503);
  }));

// The catalog (Backstage) shows openapi.json: what it lists must exist.
test('openapi.json lists endpoints that answer', () =>
  withServer({ ready: true }, async (base) => {
    const spec = JSON.parse(await readFile(new URL('../openapi.json', import.meta.url), 'utf8'));
    for (const [path, operations] of Object.entries(spec.paths)) {
      if (operations.get) assert.equal((await fetch(base + path)).status, 200, `GET ${path}`);
    }
  }));
