package server

import (
	"net/http"
	"strings"
	"testing"
	"time"

	"github.com/Aulteran/homelab-docs/waqt/internal/config"
	"github.com/Aulteran/homelab-docs/waqt/internal/schedule"
)

func TestWidget(t *testing.T) {
	h := newTestHandler(t, testOpts{}, nil)
	rec := do(h, "GET", "/widget")
	if rec.Code != 200 {
		t.Fatalf("status %d", rec.Code)
	}
	if got := rec.Header().Get("Widget-Title"); got != "Prayer Times" {
		t.Errorf("Widget-Title = %q", got)
	}
	if got := rec.Header().Get("Widget-Content-Type"); got != "html" {
		t.Errorf("Widget-Content-Type = %q", got)
	}
	if got := rec.Header().Get("Cache-Control"); got != "max-age=60" {
		t.Errorf("Cache-Control = %q", got)
	}
	body := rec.Body.String()
	// fixedNow is 15:00 in Mecca on 2026-03-20; Asr is next.
	for _, want := range []string{"Mecca", "Shawwal 1447 AH", "Fajr", "Sunrise", "Isha", "color-highlight", "list-gap-10", "in "} {
		if !strings.Contains(body, want) {
			t.Errorf("widget missing %q:\n%s", want, body)
		}
	}
	if strings.Contains(body, "<script") {
		t.Error("widget must not contain script")
	}
	if rec := do(h, "POST", "/widget"); rec.Code != http.StatusMethodNotAllowed {
		t.Errorf("POST /widget = %d", rec.Code)
	}
}

func TestWidgetEscapesLocationAndTitle(t *testing.T) {
	lookup := func(k string) (string, bool) {
		v, ok := map[string]string{
			"WAQT_LATITUDE": "21.4225", "WAQT_LONGITUDE": "39.8262", "WAQT_TIMEZONE": "Asia/Riyadh",
			"WAQT_LOCATION_NAME": `<script>alert(1)</script>`, "WAQT_WIDGET_TITLE": "Salah",
		}[k]
		return v, ok
	}
	cfg, err := config.Load(lookup, func(string) ([]byte, error) { return nil, nil })
	if err != nil {
		t.Fatal(err)
	}
	svc := schedule.New(cfg.Location(), cfg.Params(), cfg.HijriOffset)
	h := New(Deps{Cfg: cfg, Svc: svc, Now: func() time.Time { return fixedNow }})
	rec := do(h, "GET", "/widget")
	body := rec.Body.String()
	if strings.Contains(body, "<script>") || !strings.Contains(body, "&lt;script&gt;") {
		t.Errorf("location not escaped:\n%s", body)
	}
	if rec.Header().Get("Widget-Title") != "Salah" {
		t.Errorf("title = %q", rec.Header().Get("Widget-Title"))
	}
}

func TestFormatRemaining(t *testing.T) {
	for d, want := range map[int]string{0: "in <1m", 59: "in <1m", 60: "in 1m", 3599: "in 59m", 3600: "in 1h 0m", 4980: "in 1h 23m"} {
		if got := formatRemaining(time.Duration(d) * time.Second); got != want {
			t.Errorf("%ds: got %q want %q", d, got, want)
		}
	}
}

func TestUI(t *testing.T) {
	h := newTestHandler(t, testOpts{}, nil)
	cases := []struct{ path, ctype string }{
		{"/", "text/html; charset=utf-8"},
		{"/app.js", "text/javascript; charset=utf-8"},
		{"/style.css", "text/css; charset=utf-8"},
		{"/favicon.svg", "image/svg+xml"},
	}
	for _, c := range cases {
		rec := do(h, "GET", c.path)
		if rec.Code != 200 {
			t.Errorf("%s: status %d", c.path, rec.Code)
			continue
		}
		if got := rec.Header().Get("Content-Type"); got != c.ctype {
			t.Errorf("%s: Content-Type %q", c.path, got)
		}
		if rec.Header().Get("X-Content-Type-Options") != "nosniff" {
			t.Errorf("%s: missing nosniff", c.path)
		}
		if rec.Body.Len() == 0 {
			t.Errorf("%s: empty body", c.path)
		}
	}
	rec := do(h, "GET", "/")
	csp := rec.Header().Get("Content-Security-Policy")
	if !strings.Contains(csp, "default-src 'self'") || !strings.Contains(csp, "script-src 'self'") || !strings.Contains(csp, "frame-ancestors 'none'") ||
		!strings.Contains(csp, "base-uri 'none'") || !strings.Contains(csp, "form-action 'none'") {
		t.Errorf("CSP = %q", csp)
	}
	body := rec.Body.String()
	if strings.Contains(body, "http://") || strings.Contains(body, "https://") {
		t.Error("index.html must not reference external URLs")
	}
	// No inline scripts or styles: every <script> has src, and no style attributes.
	if strings.Contains(body, "<style") || strings.Contains(body, " style=") || strings.Contains(body, " onclick=") {
		t.Error("index.html must not use inline style or handlers")
	}
	for _, part := range strings.Split(body, "<script")[1:] {
		tag := part[:strings.Index(part, ">")]
		if !strings.Contains(tag, "src=") {
			t.Errorf("inline script: <script%s>", tag)
		}
	}
	if rec := do(h, "HEAD", "/"); rec.Code != 200 || rec.Body.Len() != 0 {
		t.Errorf("HEAD /: %d, %d bytes", rec.Code, rec.Body.Len())
	}
	if rec := do(h, "GET", "/nope"); rec.Code != 404 {
		t.Errorf("/nope = %d", rec.Code)
	}
	if rec := do(h, "POST", "/"); rec.Code != 405 {
		t.Errorf("POST / = %d", rec.Code)
	}
	if rec := do(h, "GET", "/index.html"); rec.Code != 404 {
		t.Errorf("/index.html = %d", rec.Code)
	}
}
