import { createApp } from './app.js';

// Below the chart's terminationGracePeriodSeconds (30) minus preStopSeconds (10).
const SHUTDOWN_TIMEOUT_MS = 15_000;

const state = { ready: false };
const port = Number(process.env.PORT ?? 8080);
const log = (message, fields = {}) =>
  console.log(JSON.stringify({ time: new Date().toISOString(), message, ...fields }));

const server = createApp(state).listen(port, () => {
  state.ready = true;
  log('listening', { port });
});

const shutdown = (signal) => {
  state.ready = false;
  log('shutting down', { signal });
  // Stops accepting, lets in-flight requests finish; idle keep-alive connections
  // would otherwise hold close() open until they time out.
  server.close((err) => {
    if (err) {
      log('shutdown incomplete', { error: err.message });
      process.exit(1);
    }
    process.exit(0);
  });
  server.closeIdleConnections();
  setTimeout(() => {
    log('shutdown timed out');
    process.exit(1);
  }, SHUTDOWN_TIMEOUT_MS).unref();
};
process.on('SIGTERM', shutdown);
process.on('SIGINT', shutdown);
