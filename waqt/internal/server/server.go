// Package server implements Waqt's HTTP surface: the JSON API, health and
// metrics endpoints, and the middleware around them.
package server

import (
	"log/slog"
	"net/http"
	"time"

	"github.com/Aulteran/homelab-docs/waqt/internal/config"
	"github.com/Aulteran/homelab-docs/waqt/internal/schedule"
)

// Deps carries everything the handlers need. Log, Now and Metrics may be nil.
type Deps struct {
	Cfg     *config.Config
	Svc     *schedule.Service
	Now     func() time.Time
	Log     *slog.Logger
	Metrics *Metrics
}

// app is the shared state of all handlers.
type app struct {
	cfg     *config.Config
	svc     *schedule.Service
	now     func() time.Time
	log     *slog.Logger
	metrics *Metrics
	mux     *http.ServeMux
}

// New builds the full handler: routes wrapped in the middleware chain
// (recover, metrics, logging, security headers, CORS).
//
// To add routes in a later phase, write a `func (a *app) registerXxx()` that
// calls a.mux.Handle/HandleFunc with Go 1.22 patterns and call it in the
// marked spot below. Specific patterns (e.g. "GET /{$}") win over the
// fallback registered last.
func New(d Deps) http.Handler {
	a := &app{cfg: d.Cfg, svc: d.Svc, now: d.Now, log: d.Log, metrics: d.Metrics, mux: http.NewServeMux()}
	if a.now == nil {
		a.now = time.Now
	}
	if a.log == nil {
		a.log = slog.New(slog.DiscardHandler)
	}
	if a.metrics == nil {
		a.metrics = NewMetrics()
	}

	a.registerAPI()
	a.registerOps()
	// Phase 8: a.registerICS()    ("GET /calendar.ics")
	// Phase 9: a.registerWidget() ("GET /widget"), a.registerUI() ("GET /{$}" and static files)
	a.mux.HandleFunc("/", a.handleFallback)

	return a.chain(a.mux)
}

// registerOps registers health and (when enabled) metrics.
func (a *app) registerOps() {
	a.mux.HandleFunc("GET /healthz", a.handleHealth)
	if a.cfg.Metrics {
		a.mux.HandleFunc("GET /metrics", a.handleMetrics)
	}
}

// NewHTTPServer returns an http.Server with conservative timeouts.
func NewHTTPServer(addr string, h http.Handler) *http.Server {
	return &http.Server{
		Addr:              addr,
		Handler:           h,
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       10 * time.Second,
		WriteTimeout:      15 * time.Second,
		IdleTimeout:       60 * time.Second,
		MaxHeaderBytes:    16 << 10,
	}
}
