package server

import (
	"bytes"
	"log/slog"
	"net/http"
	"strings"
	"testing"
	"time"

	"github.com/Aulteran/homelab-docs/waqt/internal/config"
	"github.com/Aulteran/homelab-docs/waqt/internal/schedule"
)

func icsHandler(t *testing.T, env map[string]string, log *slog.Logger) http.Handler {
	t.Helper()
	base := map[string]string{
		"WAQT_LATITUDE": "21.4225", "WAQT_LONGITUDE": "39.8262", "WAQT_TIMEZONE": "Asia/Riyadh",
		"WAQT_METHOD": "umm_al_qura", "WAQT_LOCATION_NAME": "Mecca",
	}
	for k, v := range env {
		base[k] = v
	}
	cfg, err := config.Load(func(k string) (string, bool) { v, ok := base[k]; return v, ok },
		func(string) ([]byte, error) { return nil, nil })
	if err != nil {
		t.Fatal(err)
	}
	svc := schedule.New(cfg.Location(), cfg.Params(), cfg.HijriOffset)
	return New(Deps{Cfg: cfg, Svc: svc, Log: log, Now: func() time.Time { return fixedNow }})
}

func TestICSFeed(t *testing.T) {
	h := icsHandler(t, map[string]string{"WAQT_ICS_DAYS": "7", "WAQT_ICS_ALARM_MINUTES": "10"}, nil)
	rec := do(h, "GET", "/calendar.ics?days=3")
	if rec.Code != 200 {
		t.Fatalf("status %d: %s", rec.Code, rec.Body)
	}
	if ct := rec.Header().Get("Content-Type"); ct != "text/calendar; charset=utf-8" {
		t.Errorf("content type %q", ct)
	}
	body := rec.Body.String()
	if n := strings.Count(body, "BEGIN:VEVENT"); n != 15 {
		t.Errorf("events = %d, want 15 (3 days x 5 prayers)", n)
	}
	for _, want := range []string{"X-WR-CALNAME:Prayer Times - Mecca\r\n", "X-WR-TIMEZONE:Asia/Riyadh\r\n", "DTSTAMP:20260320T120000Z\r\n", "TRIGGER:-PT10M\r\n"} {
		if !strings.Contains(body, want) {
			t.Errorf("missing %q", want)
		}
	}
	if def := do(h, "GET", "/calendar.ics"); strings.Count(def.Body.String(), "BEGIN:VEVENT") != 35 {
		t.Error("default days should be WAQT_ICS_DAYS (7 -> 35 events)")
	}
	if head := do(h, "HEAD", "/calendar.ics"); head.Code != 200 {
		t.Errorf("HEAD status %d", head.Code)
	}
	if post := do(h, "POST", "/calendar.ics"); post.Code != http.StatusMethodNotAllowed {
		t.Errorf("POST status %d", post.Code)
	}
}

func TestICSDaysBounds(t *testing.T) {
	h := icsHandler(t, map[string]string{"WAQT_ICS_DAYS": "7"}, nil)
	for _, q := range []string{"0", "8", "-1", "abc", "1.5", "99999999999999999999"} {
		if rec := do(h, "GET", "/calendar.ics?days="+q); rec.Code != 400 {
			t.Errorf("days=%s: status %d, want 400", q, rec.Code)
		}
	}
	if rec := do(h, "GET", "/calendar.ics?days=7"); rec.Code != 200 {
		t.Errorf("days=7: status %d", rec.Code)
	}
}

func TestICSToken(t *testing.T) {
	h := icsHandler(t, map[string]string{"WAQT_ICS_TOKEN": "s3cret-token"}, nil)
	for _, target := range []string{"/calendar.ics", "/calendar.ics?token=", "/calendar.ics?token=wrong", "/calendar.ics?token=s3cret-toke", "/calendar.ics?token=s3cret-token2"} {
		rec := do(h, "GET", target)
		if rec.Code != http.StatusUnauthorized {
			t.Errorf("%s: status %d, want 401", target, rec.Code)
		}
		if strings.Contains(rec.Body.String(), "BEGIN:VCALENDAR") || strings.Contains(rec.Body.String(), "s3cret") {
			t.Errorf("%s: body leaks data: %s", target, rec.Body)
		}
	}
	rec := do(h, "GET", "/calendar.ics?token=s3cret-token&days=1")
	if rec.Code != 200 || !strings.HasPrefix(rec.Body.String(), "BEGIN:VCALENDAR\r\n") {
		t.Errorf("valid token: status %d", rec.Code)
	}
	// Without a configured token the parameter is ignored.
	open := icsHandler(t, nil, nil)
	if rec := do(open, "GET", "/calendar.ics?token=anything"); rec.Code != 200 {
		t.Errorf("open feed status %d", rec.Code)
	}
}

func TestICSTokenNeverLogged(t *testing.T) {
	var buf bytes.Buffer
	h := icsHandler(t, map[string]string{"WAQT_ICS_TOKEN": "s3cret-token"}, slog.New(slog.NewTextHandler(&buf, &slog.HandlerOptions{Level: slog.LevelDebug})))
	do(h, "GET", "/calendar.ics?token=s3cret-token&days=2")
	do(h, "GET", "/calendar.ics?token=WRONGTOKEN123")
	do(h, "GET", "/calendar.ics?token=s3cret-token&days=abc")
	out := buf.String()
	for _, bad := range []string{"s3cret-token", "WRONGTOKEN123", "token=", "days=", "?"} {
		if strings.Contains(out, bad) {
			t.Errorf("log contains %q:\n%s", bad, out)
		}
	}
	if !strings.Contains(out, `route="GET /calendar.ics"`) || !strings.Contains(out, "status=401") {
		t.Errorf("expected request log lines, got:\n%s", out)
	}
}

func TestICSUIDsDoNotDependOnExactCoordinates(t *testing.T) {
	uids := func(lat, lng string) string {
		h := icsHandler(t, map[string]string{"WAQT_LATITUDE": lat, "WAQT_LONGITUDE": lng}, nil)
		var out []string
		for _, l := range strings.Split(do(h, "GET", "/calendar.ics?days=1").Body.String(), "\r\n") {
			if strings.HasPrefix(l, "UID:") {
				out = append(out, l)
			}
		}
		return strings.Join(out, "\n")
	}
	a, b := uids("21.4225", "39.8262"), uids("21.4249", "39.8301")
	if a == "" || a != b {
		t.Errorf("UIDs must be identical for coordinates that round to the same 2 decimals:\n%s\n%s", a, b)
	}
	if c := uids("21.4625", "39.8262"); c == a {
		t.Error("UIDs should differ for a different rounded location")
	}
}
