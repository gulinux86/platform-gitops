// __NAME__: created by the platform's onboard-app from its Node.js skeleton — built and
// scanned by ci-templates' service-release, pushed to ECR, pinned in app-gitops,
// deployed by Argo CD behind the shared gateway at __PATH__.
//
// What it does is beside the point; how it behaves is what the platform relies on:
//
//   - /healthz answers while the process is alive (liveness);
//   - /readyz answers 200 while it should receive traffic and 503 once it is shutting
//     down, so the endpoint is removed before the listener closes (readiness);
//   - on SIGTERM it finishes in-flight requests within SHUTDOWN_TIMEOUT_MS and exits
//     (src/server.js). The chart's preStop sleep runs first, so by then the gateway
//     and ztunnel have already stopped sending new requests.
import os from 'node:os';
import express from 'express';

export function createApp(state) {
  const app = express();
  app.disable('x-powered-by');

  app.get('/', (req, res) => {
    res.json({ service: '__NAME__', message: 'hello from the platform', pod: os.hostname() });
  });
  app.get('/healthz', (req, res) => res.sendStatus(200));
  app.get('/readyz', (req, res) => {
    if (!state.ready) return res.status(503).send('shutting down');
    res.sendStatus(200);
  });
  return app;
}
