package server

import (
	"fmt"
	"net/http"
	"strings"
	"time"
)

// statusRecorder remembers the status code and whether anything was written.
type statusRecorder struct {
	http.ResponseWriter
	status int
	wrote  bool
}

func (s *statusRecorder) WriteHeader(code int) {
	if !s.wrote {
		s.status, s.wrote = code, true
	}
	s.ResponseWriter.WriteHeader(code)
}

func (s *statusRecorder) Write(p []byte) (int, error) {
	if !s.wrote {
		s.status, s.wrote = http.StatusOK, true
	}
	return s.ResponseWriter.Write(p)
}

// Unwrap lets http.ResponseController reach the real writer.
func (s *statusRecorder) Unwrap() http.ResponseWriter { return s.ResponseWriter }

// recorder returns w itself if already wrapped, else a new recorder.
func recorder(w http.ResponseWriter) *statusRecorder {
	if sr, ok := w.(*statusRecorder); ok {
		return sr
	}
	return &statusRecorder{ResponseWriter: w}
}

// chain wraps h: recover (outermost), metrics, logging, security headers, CORS.
func (a *app) chain(h http.Handler) http.Handler {
	h = a.cors(h)
	h = securityHeaders(h)
	h = a.logging(h)
	h = a.instrument(h)
	return a.recoverPanics(h)
}

// recoverPanics turns a handler panic into a generic 500. The panic value is
// logged server-side only; the client never sees it.
func (a *app) recoverPanics(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		sr := recorder(w)
		defer func() {
			rec := recover()
			if rec == nil {
				return
			}
			if rec == http.ErrAbortHandler {
				panic(rec)
			}
			a.log.Error("panic in handler", "method", r.Method, "route", routeOf(r), "panic", fmt.Sprint(rec))
			if !sr.wrote {
				sr.Header().Set("X-Content-Type-Options", "nosniff")
				writeError(sr, http.StatusInternalServerError, "internal error")
			}
		}()
		next.ServeHTTP(sr, r)
	})
}

// routeOf is the mux pattern that served r ("" before routing or if none).
func routeOf(r *http.Request) string { return r.Pattern }

// instrument counts requests by route pattern and status. A panic in flight
// is counted as 500.
func (a *app) instrument(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		sr := recorder(w)
		done := false
		defer func() {
			code := sr.status
			if !done || !sr.wrote {
				code = http.StatusInternalServerError
			}
			a.metrics.ObserveRequest(routeOf(r), code)
		}()
		next.ServeHTTP(sr, r)
		done = true
	})
}

// logging logs method, route pattern, status and duration. It never logs the
// path or query string (they can carry tokens).
func (a *app) logging(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		sr := recorder(w)
		done := false
		defer func() {
			code := sr.status
			if !done || !sr.wrote {
				code = http.StatusInternalServerError
			}
			route := routeOf(r)
			level := a.log.Info
			if route == "GET /healthz" {
				level = a.log.Debug // container healthchecks are noisy
			}
			level("request", "method", r.Method, "route", route, "status", code,
				"duration_ms", time.Since(start).Milliseconds())
		}()
		next.ServeHTTP(sr, r)
		done = true
	})
}

func securityHeaders(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		h := w.Header()
		h.Set("X-Content-Type-Options", "nosniff")
		h.Set("Referrer-Policy", "no-referrer")
		next.ServeHTTP(w, r)
	})
}

// cors adds CORS headers to /api/ responses only when WAQT_CORS_ORIGIN is
// set, and answers preflight OPTIONS requests under /api/.
func (a *app) cors(next http.Handler) http.Handler {
	origin := a.cfg.CORSOrigin
	if origin == "" {
		return next
	}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.HasPrefix(r.URL.Path, "/api/") {
			h := w.Header()
			h.Set("Access-Control-Allow-Origin", origin)
			if origin != "*" {
				h.Add("Vary", "Origin")
			}
			if r.Method == http.MethodOptions {
				h.Set("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
				h.Set("Access-Control-Max-Age", "600")
				w.WriteHeader(http.StatusNoContent)
				return
			}
		}
		next.ServeHTTP(w, r)
	})
}
