package server

import (
	"embed"
	"net/http"
)

//go:embed web/index.html web/app.js web/style.css web/favicon.svg
var webFS embed.FS

// csp is the Content-Security-Policy for the UI: everything from this origin
// only, no inline script or style.
const csp = "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"

// registerUI registers the embedded web UI. Only the listed files are served.
func (a *app) registerUI() {
	a.mux.HandleFunc("GET /{$}", a.staticHandler("web/index.html", "text/html; charset=utf-8", true))
	a.mux.HandleFunc("GET /app.js", a.staticHandler("web/app.js", "text/javascript; charset=utf-8", false))
	a.mux.HandleFunc("GET /style.css", a.staticHandler("web/style.css", "text/css; charset=utf-8", false))
	a.mux.HandleFunc("GET /favicon.svg", a.staticHandler("web/favicon.svg", "image/svg+xml", false))
}

func (a *app) staticHandler(name, ctype string, page bool) http.HandlerFunc {
	body, err := webFS.ReadFile(name)
	if err != nil {
		panic("server: missing embedded asset " + name) // build-time bug
	}
	return func(w http.ResponseWriter, r *http.Request) {
		h := w.Header()
		h.Set("Content-Type", ctype)
		h.Set("Cache-Control", "no-cache")
		if page {
			h.Set("Content-Security-Policy", csp)
		}
		if r.Method == http.MethodHead {
			return
		}
		_, _ = w.Write(body)
	}
}
