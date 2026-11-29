package server

import (
	"bytes"
	"encoding/json"
	"log/slog"
	"math"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/Aulteran/homelab-docs/waqt/internal/config"
	"github.com/Aulteran/homelab-docs/waqt/internal/schedule"
)

var fixedNow = time.Date(2026, 3, 20, 12, 0, 0, 0, time.UTC) // 15:00 in Mecca

type testOpts struct {
	cors    string
	metrics bool
}

func newTestHandler(t *testing.T, o testOpts, log *slog.Logger) http.Handler {
	t.Helper()
	lookup := func(k string) (string, bool) {
		v, ok := map[string]string{
			"WAQT_LATITUDE": "21.4225", "WAQT_LONGITUDE": "39.8262", "WAQT_TIMEZONE": "Asia/Riyadh",
			"WAQT_METHOD": "umm_al_qura", "WAQT_LOCATION_NAME": "Mecca",
			"WAQT_CORS_ORIGIN": o.cors,
		}[k]
		if k == "WAQT_METRICS" && o.metrics {
			return "true", true
		}
		return v, ok
	}
	cfg, err := config.Load(lookup, func(string) ([]byte, error) { return nil, nil })
	if err != nil {
		t.Fatal(err)
	}
	svc := schedule.New(cfg.Location(), cfg.Params(), cfg.HijriOffset)
	return New(Deps{Cfg: cfg, Svc: svc, Now: func() time.Time { return fixedNow }, Log: log})
}

func do(h http.Handler, method, target string) *httptest.ResponseRecorder {
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, httptest.NewRequest(method, target, nil))
	return rec
}

func decode(t *testing.T, rec *httptest.ResponseRecorder, v any) {
	t.Helper()
	if err := json.Unmarshal(rec.Body.Bytes(), v); err != nil {
		t.Fatalf("bad JSON %q: %v", rec.Body.String(), err)
	}
}

func TestRoutesOK(t *testing.T) {
	h := newTestHandler(t, testOpts{}, nil)

	t.Run("today", func(t *testing.T) {
		rec := do(h, "GET", "/api/v1/today")
		if rec.Code != 200 || rec.Header().Get("Cache-Control") != "no-cache" {
			t.Fatalf("code %d cache %q", rec.Code, rec.Header().Get("Cache-Control"))
		}
		var d DayResponse
		decode(t, rec, &d)
		if d.Date != "2026-03-20" || d.Location.Name != "Mecca" || d.Method != "umm_al_qura" || d.Asr != "standard" {
			t.Errorf("unexpected %+v", d)
		}
		if d.Hijri.MonthName != "Shawwal" || d.Hijri.Formatted != "1 Shawwal 1447 AH" {
			t.Errorf("hijri %+v", d.Hijri)
		}
		if !strings.HasSuffix(d.Timings.Fajr, "+03:00") || d.Timings.Midnight == "" {
			t.Errorf("timings %+v", d.Timings)
		}
	})

	t.Run("times", func(t *testing.T) {
		rec := do(h, "GET", "/api/v1/times?date=2026-06-21")
		var d DayResponse
		decode(t, rec, &d)
		if rec.Code != 200 || d.Date != "2026-06-21" {
			t.Fatalf("code %d %+v", rec.Code, d)
		}
	})

	t.Run("month", func(t *testing.T) {
		rec := do(h, "GET", "/api/v1/month?year=2026&month=2")
		var m MonthResponse
		decode(t, rec, &m)
		if rec.Code != 200 || m.Year != 2026 || m.Month != 2 || len(m.Days) != 28 || m.Days[27].Date != "2026-02-28" {
			t.Fatalf("code %d len %d", rec.Code, len(m.Days))
		}
	})

	t.Run("next", func(t *testing.T) {
		rec := do(h, "GET", "/api/v1/next")
		var n NextResponse
		decode(t, rec, &n)
		if rec.Code != 200 || n.Prayer != "asr" || n.SecondsRemaining <= 0 || n.SecondsRemaining > 4*3600 {
			t.Fatalf("code %d %+v", rec.Code, n)
		}
		if n.Previous == nil || n.Previous.Prayer != "dhuhr" {
			t.Errorf("previous %+v", n.Previous)
		}
		if !strings.HasSuffix(n.Time, "+03:00") {
			t.Errorf("time %q", n.Time)
		}
	})

	t.Run("healthz", func(t *testing.T) {
		rec := do(h, "GET", "/healthz")
		var v map[string]string
		decode(t, rec, &v)
		if rec.Code != 200 || v["status"] != "ok" || v["version"] == "" {
			t.Fatalf("code %d %v", rec.Code, v)
		}
	})

	t.Run("head", func(t *testing.T) {
		srv := httptest.NewServer(h)
		defer srv.Close()
		resp, err := srv.Client().Head(srv.URL + "/api/v1/today")
		if err != nil {
			t.Fatal(err)
		}
		resp.Body.Close()
		if resp.StatusCode != 200 || resp.Header.Get("Content-Type") != "application/json" {
			t.Errorf("code %d type %q", resp.StatusCode, resp.Header.Get("Content-Type"))
		}
	})
}

func TestNextAfterIshaIsTomorrowFajr(t *testing.T) {
	h := newTestHandler(t, testOpts{}, nil)
	saved := fixedNow
	t.Cleanup(func() { fixedNow = saved })
	fixedNow = time.Date(2026, 3, 20, 21, 0, 0, 0, time.UTC) // 00:00 Mar 21 in Mecca, after Isha
	var n NextResponse
	decode(t, do(h, "GET", "/api/v1/next"), &n)
	if n.Prayer != "fajr" || !strings.HasPrefix(n.Time, "2026-03-21T") || n.Previous == nil || n.Previous.Prayer != "isha" {
		t.Errorf("got %+v", n)
	}
}

func TestBadRequests(t *testing.T) {
	h := newTestHandler(t, testOpts{}, nil)
	long := strings.Repeat("a", 300)
	tests := []string{
		"/api/v1/times", "/api/v1/times?date=", "/api/v1/times?date=2026-2-1",
		"/api/v1/times?date=2026-02-30", "/api/v1/times?date=1800-01-01",
		"/api/v1/times?date=2026-01-01&x=" + long,
		"/api/v1/month", "/api/v1/month?year=2026", "/api/v1/month?year=1899&month=1",
		"/api/v1/month?year=2201&month=1", "/api/v1/month?year=2026&month=0",
		"/api/v1/month?year=2026&month=13", "/api/v1/month?year=abc&month=1",
	}
	for _, target := range tests {
		rec := do(h, "GET", target)
		var e map[string]string
		decode(t, rec, &e)
		if rec.Code != 400 || e["error"] == "" {
			t.Errorf("%s: code %d body %s", target, rec.Code, rec.Body.String())
		}
	}
}

func TestNotFoundAndMethods(t *testing.T) {
	h := newTestHandler(t, testOpts{}, nil)
	rec := do(h, "GET", "/nope")
	if rec.Code != 404 || !strings.Contains(rec.Body.String(), `"error"`) {
		t.Errorf("404: %d %s", rec.Code, rec.Body.String())
	}
	for _, m := range []string{"POST", "PUT", "DELETE", "PATCH", "OPTIONS"} {
		for _, p := range []string{"/api/v1/today", "/healthz", "/anything"} {
			rec := do(h, m, p)
			if rec.Code != 405 || rec.Header().Get("Allow") != "GET, HEAD" {
				t.Errorf("%s %s: code %d allow %q", m, p, rec.Code, rec.Header().Get("Allow"))
			}
		}
	}
}

func TestPolarIs422(t *testing.T) {
	cfg := config.Default()
	cfg.Latitude, cfg.Longitude, cfg.Timezone = 78, 15, "UTC"
	svc := schedule.New(cfg.Location(), cfg.Params(), 0)
	h := New(Deps{Cfg: &cfg, Svc: svc, Now: func() time.Time { return fixedNow }})
	rec := do(h, "GET", "/api/v1/times?date=2026-06-21")
	if rec.Code != 422 || !strings.Contains(rec.Body.String(), "sun does not rise or set") {
		t.Errorf("code %d body %s", rec.Code, rec.Body.String())
	}
}

func TestSecurityHeaders(t *testing.T) {
	h := newTestHandler(t, testOpts{}, nil)
	for _, p := range []string{"/api/v1/today", "/healthz", "/nope"} {
		rec := do(h, "GET", p)
		if rec.Header().Get("X-Content-Type-Options") != "nosniff" || rec.Header().Get("Referrer-Policy") != "no-referrer" {
			t.Errorf("%s: headers %v", p, rec.Header())
		}
	}
}

func TestCORS(t *testing.T) {
	t.Run("off by default", func(t *testing.T) {
		h := newTestHandler(t, testOpts{}, nil)
		if v := do(h, "GET", "/api/v1/today").Header().Get("Access-Control-Allow-Origin"); v != "" {
			t.Errorf("unexpected CORS header %q", v)
		}
	})
	t.Run("configured", func(t *testing.T) {
		h := newTestHandler(t, testOpts{cors: "https://example.org"}, nil)
		rec := do(h, "GET", "/api/v1/today")
		if rec.Header().Get("Access-Control-Allow-Origin") != "https://example.org" || rec.Header().Get("Vary") != "Origin" {
			t.Errorf("headers %v", rec.Header())
		}
		pre := do(h, "OPTIONS", "/api/v1/today")
		if pre.Code != 204 || pre.Header().Get("Access-Control-Allow-Methods") == "" {
			t.Errorf("preflight %d %v", pre.Code, pre.Header())
		}
		if v := do(h, "GET", "/healthz").Header().Get("Access-Control-Allow-Origin"); v != "" {
			t.Errorf("CORS leaked to /healthz: %q", v)
		}
		if v := do(h, "OPTIONS", "/healthz").Code; v != 405 {
			t.Errorf("OPTIONS /healthz = %d", v)
		}
	})
	t.Run("wildcard", func(t *testing.T) {
		h := newTestHandler(t, testOpts{cors: "*"}, nil)
		rec := do(h, "GET", "/api/v1/today")
		if rec.Header().Get("Access-Control-Allow-Origin") != "*" || rec.Header().Get("Vary") != "" {
			t.Errorf("headers %v", rec.Header())
		}
	})
}

func TestMetrics(t *testing.T) {
	if rec := do(newTestHandler(t, testOpts{}, nil), "GET", "/metrics"); rec.Code != 404 {
		t.Errorf("disabled /metrics = %d, want 404", rec.Code)
	}

	h := newTestHandler(t, testOpts{metrics: true}, nil)
	do(h, "GET", "/api/v1/today")
	do(h, "GET", "/api/v1/times?date=bad")
	do(h, "GET", "/nope")
	rec := do(h, "GET", "/metrics")
	if rec.Code != 200 || rec.Header().Get("Content-Type") != "text/plain; version=0.0.4; charset=utf-8" {
		t.Fatalf("code %d type %q", rec.Code, rec.Header().Get("Content-Type"))
	}
	body := rec.Body.String()
	for _, want := range []string{
		"# TYPE waqt_build_info gauge\n",
		`waqt_build_info{version="dev",goversion="go`,
		`waqt_http_requests_total{route="GET /api/v1/today",code="200"} 1`,
		`waqt_http_requests_total{route="GET /api/v1/times",code="400"} 1`,
		`waqt_http_requests_total{route="/",code="404"} 1`,
		`waqt_next_prayer_timestamp_seconds{prayer="asr"} `,
		"# TYPE waqt_notifications_total counter\n",
	} {
		if !strings.Contains(body, want) {
			t.Errorf("metrics missing %q:\n%s", want, body)
		}
	}
	if !strings.HasSuffix(body, "\n") {
		t.Error("exposition must end with a newline")
	}
	for _, line := range strings.Split(strings.TrimSuffix(body, "\n"), "\n") {
		if line == "" {
			t.Error("blank line in exposition")
		}
	}
}

func TestMetricsNotificationsAndEscaping(t *testing.T) {
	m := NewMetrics()
	m.IncNotification("ntfy", "ok")
	m.IncNotification("ntfy", "ok")
	m.ObserveRequest("GET /x\"y", 200)
	out := string(m.Render())
	if !strings.Contains(out, `waqt_notifications_total{channel="ntfy",result="ok"} 2`) ||
		!strings.Contains(out, `route="GET /x\"y"`) {
		t.Errorf("render:\n%s", out)
	}
}

func TestLogsHaveNoQueryString(t *testing.T) {
	var buf bytes.Buffer
	h := newTestHandler(t, testOpts{}, slog.New(slog.NewTextHandler(&buf, nil)))
	do(h, "GET", "/api/v1/times?date=2026-03-20&token=SECRET123")
	do(h, "GET", "/nope?token=SECRET123")
	out := buf.String()
	for _, bad := range []string{"SECRET123", "token", "date=2026", "?"} {
		if strings.Contains(out, bad) {
			t.Errorf("log contains %q:\n%s", bad, out)
		}
	}
	for _, want := range []string{"method=GET", `route="GET /api/v1/times"`, "status=200", "duration_ms="} {
		if !strings.Contains(out, want) {
			t.Errorf("log missing %q:\n%s", want, out)
		}
	}
}

func TestRecoverDoesNotLeak(t *testing.T) {
	var buf bytes.Buffer
	a := &app{cfg: &config.Config{}, log: slog.New(slog.NewTextHandler(&buf, nil)), metrics: NewMetrics(), mux: http.NewServeMux()}
	a.mux.HandleFunc("GET /boom", func(http.ResponseWriter, *http.Request) { panic("secret-internal-detail") })
	h := a.chain(a.mux)

	rec := do(h, "GET", "/boom?token=abc")
	if rec.Code != 500 || strings.Contains(rec.Body.String(), "secret-internal-detail") ||
		!strings.Contains(rec.Body.String(), `"error":"internal error"`) {
		t.Errorf("code %d body %q", rec.Code, rec.Body.String())
	}
	if strings.Contains(buf.String(), "token") || !strings.Contains(buf.String(), "secret-internal-detail") {
		t.Errorf("server log wrong:\n%s", buf.String())
	}
	if !strings.Contains(string(a.metrics.Render()), `route="GET /boom",code="500"`) {
		t.Errorf("panic not counted as 500:\n%s", a.metrics.Render())
	}
}

func TestNewHTTPServerTimeouts(t *testing.T) {
	s := NewHTTPServer("127.0.0.1:0", http.NotFoundHandler())
	if s.ReadHeaderTimeout != 5*time.Second || s.ReadTimeout != 10*time.Second ||
		s.WriteTimeout != 15*time.Second || s.IdleTimeout != 60*time.Second || s.MaxHeaderBytes != 16<<10 {
		t.Errorf("unexpected server settings %+v", s)
	}
}

func TestAPIRoundsCoordinates(t *testing.T) {
	h := newTestHandler(t, testOpts{}, nil)
	var d DayResponse
	rec := do(h, "GET", "/api/v1/today")
	decode(t, rec, &d)
	if d.Location.Latitude != 21.42 || d.Location.Longitude != 39.83 {
		t.Errorf("default must round to 2 decimals, got %v,%v", d.Location.Latitude, d.Location.Longitude)
	}
	if strings.Contains(rec.Body.String(), "21.4225") || strings.Contains(rec.Body.String(), "39.8262") {
		t.Error("exact coordinates leaked in API body")
	}
}

func TestRoundCoord(t *testing.T) {
	for _, c := range []struct {
		v    float64
		dec  int
		want float64
	}{{21.4225, 2, 21.42}, {-0.004, 2, 0}, {39.8262, 0, 40}, {39.8262, 6, 39.8262}, {1.23456789, 9, 1.234568}, {1.5, -3, 2}} {
		if got := roundCoord(c.v, c.dec); got != c.want {
			t.Errorf("roundCoord(%v,%d) = %v, want %v", c.v, c.dec, got, c.want)
		}
	}
	if math.Signbit(roundCoord(-0.004, 2)) {
		t.Error("negative zero must be normalised")
	}
}
