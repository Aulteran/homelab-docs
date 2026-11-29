package notify

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/Aulteran/homelab-docs/waqt/internal/prayer"
)

var testMsg = Message{
	Title: "Fajr time", Body: "It is time for Fajr", Prayer: prayer.Fajr,
	Time:          time.Date(2026, 3, 20, 4, 58, 0, 0, time.FixedZone("AST", 3*3600)),
	MinutesBefore: 10, Location: "Mecca", Hijri: "1 Shawwal 1447 AH",
}

func fastRetries(n Notifier) {
	switch v := n.(type) {
	case *ntfy:
		v.delays = []time.Duration{time.Millisecond, time.Millisecond}
	case *discord:
		v.delays = []time.Duration{time.Millisecond, time.Millisecond}
	case *webhook:
		v.delays = []time.Duration{time.Millisecond, time.Millisecond}
	}
}

func TestNtfyRequest(t *testing.T) {
	var gotBody, gotAuth, gotTitle, gotTags, gotPrio, gotMethod string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		b, _ := io.ReadAll(r.Body)
		gotBody, gotAuth, gotTitle = string(b), r.Header.Get("Authorization"), r.Header.Get("Title")
		gotTags, gotPrio, gotMethod = r.Header.Get("Tags"), r.Header.Get("Priority"), r.Method
	}))
	defer srv.Close()
	n := NewNtfy(srv.URL+"/topic", "tok123", nil)
	if err := n.Send(context.Background(), testMsg); err != nil {
		t.Fatal(err)
	}
	if gotMethod != "POST" || gotBody != testMsg.Body || gotTitle != testMsg.Title ||
		gotTags != "mosque" || gotPrio != "default" || gotAuth != "Bearer tok123" {
		t.Fatalf("bad request: %q %q %q %q %q %q", gotMethod, gotBody, gotTitle, gotTags, gotPrio, gotAuth)
	}
	if n.Name() != "ntfy" {
		t.Fatal(n.Name())
	}
}

func TestNtfyNoTokenNoAuthHeader(t *testing.T) {
	var auth []string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { auth = r.Header.Values("Authorization") }))
	defer srv.Close()
	if err := NewNtfy(srv.URL, "", nil).Send(context.Background(), testMsg); err != nil {
		t.Fatal(err)
	}
	if len(auth) != 0 {
		t.Fatalf("unexpected Authorization header %v", auth)
	}
}

func TestNtfyTitleHeaderInjection(t *testing.T) {
	var title string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { title = r.Header.Get("Title") }))
	defer srv.Close()
	m := testMsg
	m.Title = "Fajr\r\nX-Evil: 1"
	if err := NewNtfy(srv.URL, "", nil).Send(context.Background(), m); err != nil {
		t.Fatal(err)
	}
	if strings.ContainsAny(title, "\r\n") {
		t.Fatalf("control chars in title %q", title)
	}
}

func TestDiscordPayload(t *testing.T) {
	var got map[string]any
	var ct string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		ct = r.Header.Get("Content-Type")
		_ = json.NewDecoder(r.Body).Decode(&got)
		w.WriteHeader(http.StatusNoContent)
	}))
	defer srv.Close()
	n := NewDiscord(srv.URL+"/api/webhooks/1/secret", nil)
	if err := n.Send(context.Background(), testMsg); err != nil {
		t.Fatal(err)
	}
	content, _ := got["content"].(string)
	if got["username"] != "Waqt" || !strings.Contains(content, "Fajr time") || !strings.Contains(content, testMsg.Body) {
		t.Fatalf("payload %v", got)
	}
	am, ok := got["allowed_mentions"].(map[string]any)
	parse, hasParse := am["parse"].([]any)
	if !ok || !hasParse || len(parse) != 0 {
		t.Fatalf("allowed_mentions must be {\"parse\":[]}, got %v", got["allowed_mentions"])
	}
	if !strings.HasPrefix(ct, "application/json") {
		t.Fatal(ct)
	}
}

func TestDiscordHonoursRetryAfterOnce(t *testing.T) {
	var calls atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		w.WriteHeader(http.StatusTooManyRequests)
		_, _ = io.WriteString(w, `{"message":"rate limited","retry_after":0.01}`)
	}))
	defer srv.Close()
	n := NewDiscord(srv.URL, nil)
	fastRetries(n)
	err := n.Send(context.Background(), testMsg)
	if err == nil || !strings.Contains(err.Error(), "429") {
		t.Fatalf("want 429 error, got %v", err)
	}
	if calls.Load() != 2 {
		t.Fatalf("429 must be retried exactly once, got %d calls", calls.Load())
	}
}

func TestDiscordRateLimitThenOK(t *testing.T) {
	var calls atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if calls.Add(1) == 1 {
			w.WriteHeader(http.StatusTooManyRequests)
			_, _ = io.WriteString(w, `{"retry_after":0.01}`)
			return
		}
		w.WriteHeader(http.StatusNoContent)
	}))
	defer srv.Close()
	n := NewDiscord(srv.URL, nil)
	fastRetries(n)
	if err := n.Send(context.Background(), testMsg); err != nil {
		t.Fatal(err)
	}
	if calls.Load() != 2 {
		t.Fatal(calls.Load())
	}
}

func TestRetryAfterCap(t *testing.T) {
	if d := retryAfter([]byte(`{"retry_after":9999}`)); d != maxRateWait {
		t.Fatal(d)
	}
	if d := retryAfter([]byte(`garbage`)); d != time.Second {
		t.Fatal(d)
	}
}

func TestWebhookPayload(t *testing.T) {
	var got map[string]any
	var auth string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		auth = r.Header.Get("Authorization")
		_ = json.NewDecoder(r.Body).Decode(&got)
	}))
	defer srv.Close()
	if err := NewWebhook(srv.URL, "wh-token", nil).Send(context.Background(), testMsg); err != nil {
		t.Fatal(err)
	}
	want := map[string]any{
		"event": "prayer", "prayer": "fajr", "time": "2026-03-20T04:58:00+03:00",
		"minutes_before": float64(10), "location": "Mecca", "hijri": "1 Shawwal 1447 AH",
	}
	if len(got) != len(want) {
		t.Fatalf("payload %v", got)
	}
	for k, v := range want {
		if got[k] != v {
			t.Fatalf("%s: got %v want %v", k, got[k], v)
		}
	}
	if auth != "Bearer wh-token" {
		t.Fatal(auth)
	}
}

func TestRetryOn5xxThenSuccess(t *testing.T) {
	var calls atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if calls.Add(1) < 3 {
			w.WriteHeader(http.StatusBadGateway)
		}
	}))
	defer srv.Close()
	n := NewWebhook(srv.URL, "", nil)
	fastRetries(n)
	if err := n.Send(context.Background(), testMsg); err != nil {
		t.Fatal(err)
	}
	if calls.Load() != 3 {
		t.Fatal(calls.Load())
	}
}

func TestRetryGivesUpAfterTwoRetries(t *testing.T) {
	var calls atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		w.WriteHeader(http.StatusInternalServerError)
	}))
	defer srv.Close()
	n := NewNtfy(srv.URL, "", nil)
	fastRetries(n)
	if err := n.Send(context.Background(), testMsg); err == nil {
		t.Fatal("want error")
	}
	if calls.Load() != 3 {
		t.Fatal(calls.Load())
	}
}

func TestNoRetryOn4xx(t *testing.T) {
	var calls atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		w.WriteHeader(http.StatusUnauthorized)
	}))
	defer srv.Close()
	n := NewWebhook(srv.URL, "", nil)
	fastRetries(n)
	if err := n.Send(context.Background(), testMsg); err == nil {
		t.Fatal("want error")
	}
	if calls.Load() != 1 {
		t.Fatal(calls.Load())
	}
}

func TestRedirectsNotFollowed(t *testing.T) {
	var otherHit atomic.Bool
	other := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { otherHit.Store(true) }))
	defer other.Close()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, other.URL, http.StatusTemporaryRedirect)
	}))
	defer srv.Close()
	// Even a caller-supplied client that allows redirects must not follow.
	n := NewWebhook(srv.URL, "secret-token", &http.Client{Timeout: time.Second})
	err := n.Send(context.Background(), testMsg)
	if err == nil || !strings.Contains(err.Error(), "307") {
		t.Fatalf("want redirect status error, got %v", err)
	}
	if otherHit.Load() {
		t.Fatal("redirect was followed")
	}
}

func TestErrorsDoNotLeakURLOrToken(t *testing.T) {
	// Closed server: connection refused, whose raw error contains the URL.
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {}))
	url := srv.URL + "/topic-secret-xyz"
	srv.Close()
	for _, n := range []Notifier{
		NewNtfy(url, "tok-secret", nil),
		NewDiscord(url, nil),
		NewWebhook(url, "tok-secret", nil),
	} {
		fastRetries(n)
		err := n.Send(context.Background(), testMsg)
		if err == nil {
			t.Fatalf("%s: want error", n.Name())
		}
		for _, bad := range []string{"topic-secret-xyz", "tok-secret", "127.0.0.1", "http"} {
			if strings.Contains(err.Error(), bad) {
				t.Fatalf("%s: error leaks %q: %v", n.Name(), bad, err)
			}
		}
	}
	// Invalid URL: *url.Error from NewRequest also embeds the URL.
	err := NewNtfy("http://bad host/secret-path", "", nil).Send(context.Background(), testMsg)
	if err == nil || strings.Contains(err.Error(), "secret-path") {
		t.Fatalf("invalid URL error: %v", err)
	}
}

func TestStatusErrorHasNoBody(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusForbidden)
		_, _ = io.WriteString(w, "echo: secret-token")
	}))
	defer srv.Close()
	err := NewWebhook(srv.URL, "secret-token", nil).Send(context.Background(), testMsg)
	if err == nil || strings.Contains(err.Error(), "secret-token") {
		t.Fatal(err)
	}
}

func TestContextCancelStopsRetry(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusInternalServerError)
	}))
	defer srv.Close()
	n := NewNtfy(srv.URL, "", nil)
	n.(*ntfy).delays = []time.Duration{time.Hour, time.Hour}
	ctx, cancel := context.WithCancel(context.Background())
	go func() { time.Sleep(50 * time.Millisecond); cancel() }()
	start := time.Now()
	if err := n.Send(ctx, testMsg); err == nil {
		t.Fatal("want error")
	}
	if time.Since(start) > 5*time.Second {
		t.Fatal("did not stop on cancel")
	}
}

func TestHTTPClientDefaults(t *testing.T) {
	c := NewHTTPClient()
	if c.Timeout != 10*time.Second {
		t.Fatal(c.Timeout)
	}
	if err := c.CheckRedirect(nil, nil); err != http.ErrUseLastResponse {
		t.Fatal(err)
	}
}
