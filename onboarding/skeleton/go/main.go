// __NAME__: created by the platform's onboard-app from its service skeleton — built and
// scanned by ci-templates' service-release, pushed to ECR, pinned in app-gitops,
// deployed by Argo CD behind the shared gateway at __PATH__.
//
// What it does is beside the point; how it behaves is what the platform relies on:
//
//   - /healthz answers while the process is alive (liveness);
//   - /readyz answers 200 while it should receive traffic and 503 once it is shutting
//     down, so the endpoint is removed before the listener closes (readiness);
//   - on SIGTERM it finishes in-flight requests within shutdownTimeout and exits.
//     The chart's preStop sleep runs first, so by then the gateway and ztunnel have
//     already stopped sending new requests.
package main

import (
	"context"
	"encoding/json"
	"errors"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"sync/atomic"
	"syscall"
	"time"
)

// Below the chart's terminationGracePeriodSeconds (30) minus preStopSeconds (10).
const shutdownTimeout = 15 * time.Second

func newMux(ready *atomic.Bool, hostname string) *http.ServeMux {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /{$}", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(map[string]string{
			"service":  "__NAME__",
			"message":  "hello from the platform",
			"pod":      hostname,
		})
	})
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
	})
	mux.HandleFunc("GET /readyz", func(w http.ResponseWriter, r *http.Request) {
		if !ready.Load() {
			http.Error(w, "shutting down", http.StatusServiceUnavailable)
			return
		}
		w.WriteHeader(http.StatusOK)
	})
	return mux
}

func main() {
	logger := slog.New(slog.NewJSONHandler(os.Stdout, nil))
	addr := ":" + envOr("PORT", "8080")
	hostname, _ := os.Hostname()

	var ready atomic.Bool
	srv := &http.Server{
		Addr:              addr,
		Handler:           newMux(&ready, hostname),
		ReadHeaderTimeout: 5 * time.Second,
	}

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, os.Interrupt)
	defer stop()

	go func() {
		logger.Info("listening", "addr", addr)
		if err := srv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			logger.Error("server failed", "err", err)
			os.Exit(1)
		}
	}()
	ready.Store(true)

	<-ctx.Done()
	ready.Store(false)
	logger.Info("shutting down")
	shutdownCtx, cancel := context.WithTimeout(context.Background(), shutdownTimeout)
	defer cancel()
	if err := srv.Shutdown(shutdownCtx); err != nil {
		logger.Error("shutdown incomplete", "err", err)
		os.Exit(1)
	}
}

func envOr(key, fallback string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return fallback
}
