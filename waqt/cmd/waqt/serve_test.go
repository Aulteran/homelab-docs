package main

import (
	"bytes"
	"context"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/Aulteran/homelab-docs/waqt/internal/config"
	"github.com/Aulteran/homelab-docs/waqt/internal/server"
)

func TestServeAndShutdown(t *testing.T) {
	meccaEnv(t)
	cfg, err := config.Load(func(k string) (string, bool) {
		return os.LookupEnv(k)
	}, func(string) ([]byte, error) { return nil, nil })
	if err != nil {
		t.Fatal(err)
	}
	cfg.Listen = "127.0.0.1:0" // config rejects port 0; tests want a free port

	ctx, cancel := context.WithCancel(context.Background())
	ready := make(chan net.Addr, 1)
	done := make(chan error, 1)
	var logs bytes.Buffer
	go func() { done <- serve(ctx, cfg, &logs, ready) }()

	addr := (<-ready).String()
	resp, err := http.Get("http://" + addr + "/api/v1/today")
	if err != nil {
		t.Fatal(err)
	}
	body, _ := io.ReadAll(resp.Body)
	resp.Body.Close()
	if resp.StatusCode != 200 || !strings.Contains(string(body), `"name":"Mecca"`) {
		t.Fatalf("status %d body %s", resp.StatusCode, body)
	}
	if err := probe("http://" + addr + "/healthz"); err != nil {
		t.Errorf("probe: %v", err)
	}

	cancel()
	select {
	case err := <-done:
		if err != nil {
			t.Errorf("serve returned %v", err)
		}
	case <-time.After(5 * time.Second):
		t.Fatal("serve did not shut down")
	}
	if !strings.Contains(logs.String(), "shutting down") {
		t.Errorf("logs: %s", logs.String())
	}
}

func TestProbe(t *testing.T) {
	ok := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		io.WriteString(w, `{"status":"ok","version":"x"}`)
	}))
	defer ok.Close()
	if err := probe(ok.URL); err != nil {
		t.Errorf("healthy: %v", err)
	}

	bad := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Error(w, "nope", http.StatusServiceUnavailable)
	}))
	defer bad.Close()
	if err := probe(bad.URL); err == nil {
		t.Error("503 should fail")
	}

	wrong := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { io.WriteString(w, "hi") }))
	defer wrong.Close()
	if err := probe(wrong.URL); err == nil {
		t.Error("wrong body should fail")
	}

	ln, _ := net.Listen("tcp", "127.0.0.1:0")
	url := "http://" + ln.Addr().String()
	ln.Close()
	if err := probe(url); err == nil {
		t.Error("closed port should fail")
	}
}

func TestHealthcheckCmd(t *testing.T) {
	meccaEnv(t)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/healthz" {
			t.Errorf("path %q", r.URL.Path)
		}
		io.WriteString(w, `{"status":"ok"}`)
	}))
	defer srv.Close()
	t.Setenv("WAQT_LISTEN", strings.TrimPrefix(srv.URL, "http://"))
	if code, _, errs := runCLI("healthcheck"); code != 0 {
		t.Errorf("code %d: %s", code, errs)
	}

	srv.Close()
	if code, _, _ := runCLI("healthcheck"); code != 1 {
		t.Errorf("closed server: code %d, want 1", code)
	}
}

func TestHealthURL(t *testing.T) {
	tests := map[string]string{
		"0.0.0.0:8080":     "http://127.0.0.1:8080/healthz",
		":9000":            "http://127.0.0.1:9000/healthz",
		"[::]:8080":        "http://127.0.0.1:8080/healthz",
		"127.0.0.1:8080":   "http://127.0.0.1:8080/healthz",
		"192.168.1.5:8081": "http://192.168.1.5:8081/healthz",
		"[::1]:8080":       "http://[::1]:8080/healthz",
		"localhost:8080":   "http://127.0.0.1:8080/healthz",
	}
	for in, want := range tests {
		if got := healthURL(in); got != want {
			t.Errorf("healthURL(%q) = %q, want %q", in, got, want)
		}
	}
}

func TestNotifierStartsOnlyWhenConfigured(t *testing.T) {
	meccaEnv(t)
	load := func(extra map[string]string) *config.Config {
		cfg, err := config.Load(func(k string) (string, bool) {
			if v, ok := extra[k]; ok {
				return v, true
			}
			return os.LookupEnv(k)
		}, func(string) ([]byte, error) { return nil, nil })
		if err != nil {
			t.Fatal(err)
		}
		return cfg
	}
	cfg := load(nil)
	if cfg.NotifyEnabled() || len(buildNotifiers(cfg)) != 0 {
		t.Fatal("notifications must be disabled without targets")
	}
	select {
	case <-startNotifier(context.Background(), cfg, newService(cfg), server.NewMetrics(), newLogger(cfg, io.Discard)):
	case <-time.After(time.Second):
		t.Fatal("disabled notifier should return a closed channel")
	}

	cfg = load(map[string]string{
		"WAQT_NTFY_URL":    "https://ntfy.example/topic",
		"WAQT_WEBHOOK_URL": "https://hooks.example/x",
	})
	if !cfg.NotifyEnabled() {
		t.Fatal("want enabled")
	}
	var names []string
	for _, n := range buildNotifiers(cfg) {
		names = append(names, n.Name())
	}
	if strings.Join(names, ",") != "ntfy,webhook" {
		t.Fatalf("notifiers %v", names)
	}
	var logs bytes.Buffer
	ctx, cancel := context.WithCancel(context.Background())
	done := startNotifier(ctx, cfg, newService(cfg), server.NewMetrics(), newLogger(cfg, &logs))
	cancel()
	select {
	case <-done:
	case <-time.After(5 * time.Second):
		t.Fatal("notifier did not stop with the context")
	}
	if strings.Contains(logs.String(), "ntfy.example") || strings.Contains(logs.String(), "hooks.example") {
		t.Fatalf("logs leak a URL: %s", logs.String())
	}
}
