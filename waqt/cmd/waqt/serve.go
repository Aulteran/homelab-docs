package main

import (
	"context"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net"
	"net/http"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"

	"github.com/Aulteran/homelab-docs/waqt/internal/config"
	"github.com/Aulteran/homelab-docs/waqt/internal/notify"
	"github.com/Aulteran/homelab-docs/waqt/internal/schedule"
	"github.com/Aulteran/homelab-docs/waqt/internal/server"
	"github.com/Aulteran/homelab-docs/waqt/internal/version"
)

const shutdownTimeout = 10 * time.Second

func newLogger(cfg *config.Config, w io.Writer) *slog.Logger {
	var level slog.Level
	if err := level.UnmarshalText([]byte(cfg.LogLevel)); err != nil {
		level = slog.LevelInfo
	}
	opts := &slog.HandlerOptions{Level: level}
	if cfg.LogFormat == "json" {
		return slog.New(slog.NewJSONHandler(w, opts))
	}
	return slog.New(slog.NewTextHandler(w, opts))
}

// serveCmd runs the HTTP server until SIGINT/SIGTERM, then shuts down
// gracefully.
func serveCmd(args []string, stdout, stderr io.Writer) int {
	if code, ok := noArgs("serve", args, stderr); !ok {
		return code
	}
	cfg, err := loadConfig(stderr)
	if err != nil {
		fmt.Fprintf(stderr, "waqt: invalid configuration:\n%v\n", err)
		return exitError
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	if err := serve(ctx, cfg, stderr, nil); err != nil {
		fmt.Fprintf(stderr, "waqt serve: %v\n", err)
		return exitError
	}
	return exitOK
}

// serve listens on cfg.Listen and blocks until ctx is cancelled or the
// server fails. ready, if non-nil, receives the bound address.
func serve(ctx context.Context, cfg *config.Config, logOut io.Writer, ready chan<- net.Addr) error {
	log := newLogger(cfg, logOut)
	svc := newService(cfg)
	metrics := server.NewMetrics()
	handler := server.New(server.Deps{Cfg: cfg, Svc: svc, Now: time.Now, Log: log, Metrics: metrics})
	srv := server.NewHTTPServer(cfg.Listen, handler)

	ln, err := net.Listen("tcp", cfg.Listen)
	if err != nil {
		return err
	}
	log.Info("waqt listening", "addr", ln.Addr().String(), "version", version.Version,
		"method", cfg.Method, "metrics", cfg.Metrics)
	if ready != nil {
		ready <- ln.Addr()
	}

	// The notifier shares the server's shutdown context and metrics, and
	// stops when serve returns for any reason.
	nctx, ncancel := context.WithCancel(ctx)
	notifierDone := startNotifier(nctx, cfg, svc, metrics, log)
	defer func() {
		ncancel()
		select {
		case <-notifierDone:
		case <-time.After(shutdownTimeout):
		}
	}()

	errc := make(chan error, 1)
	go func() { errc <- srv.Serve(ln) }()

	select {
	case err := <-errc:
		if errors.Is(err, http.ErrServerClosed) {
			return nil
		}
		return err
	case <-ctx.Done():
	}
	log.Info("shutting down")
	sctx, cancel := context.WithTimeout(context.Background(), shutdownTimeout)
	defer cancel()
	if err := srv.Shutdown(sctx); err != nil {
		_ = srv.Close()
		return fmt.Errorf("shutdown: %w", err)
	}
	return nil
}

// buildNotifiers creates one notifier per configured target. The returned
// values hold secrets; never log them.
func buildNotifiers(cfg *config.Config) []notify.Notifier {
	client := notify.NewHTTPClient()
	var ns []notify.Notifier
	if cfg.NtfyURL != "" {
		ns = append(ns, notify.NewNtfy(cfg.NtfyURL, cfg.NtfyToken, client))
	}
	if cfg.DiscordWebhookURL != "" {
		ns = append(ns, notify.NewDiscord(cfg.DiscordWebhookURL, client))
	}
	if cfg.WebhookURL != "" {
		ns = append(ns, notify.NewWebhook(cfg.WebhookURL, cfg.WebhookToken, client))
	}
	return ns
}

// startNotifier runs the notification scheduler when at least one target is
// configured. The returned channel is closed when it has stopped (it is
// closed immediately when notifications are disabled).
func startNotifier(ctx context.Context, cfg *config.Config, svc *schedule.Service, m *server.Metrics, log *slog.Logger) <-chan struct{} {
	done := make(chan struct{})
	if !cfg.NotifyEnabled() {
		close(done)
		return done
	}
	ns := buildNotifiers(cfg)
	names := make([]string, len(ns))
	for i, n := range ns {
		names[i] = n.Name()
	}
	sched := notify.NewScheduler(svc, ns, notify.SchedulerOptions{
		Prayers:   cfg.NotifyPrayerSet(),
		Before:    cfg.NotifyBefore,
		StatePath: cfg.StateFile,
		Logger:    log,
		Metrics:   m,
		Location:  cfg.LocationName,
	})
	log.Info("notifications enabled", "channels", names, "prayers", cfg.NotifyPrayers, "before", cfg.NotifyBefore)
	go func() {
		defer close(done)
		_ = sched.Run(ctx)
	}()
	return done
}

// healthcheckCmd probes /healthz on the configured port and exits 0 when the
// server answers {"status":"ok"} within 3 seconds.
func healthcheckCmd(args []string, stdout, stderr io.Writer) int {
	if code, ok := noArgs("healthcheck", args, stderr); !ok {
		return code
	}
	cfg, err := loadConfig(io.Discard)
	if err != nil {
		fmt.Fprintf(stderr, "waqt healthcheck: invalid configuration: %v\n", err)
		return exitError
	}
	if err := probe(healthURL(cfg.Listen)); err != nil {
		fmt.Fprintf(stderr, "waqt healthcheck: %v\n", err)
		return exitError
	}
	return exitOK
}

// healthURL targets loopback when the server listens on a wildcard address,
// and the explicit host otherwise.
func healthURL(listen string) string {
	host, port, err := net.SplitHostPort(listen)
	if err != nil {
		return "http://127.0.0.1:8080/healthz"
	}
	if ip := net.ParseIP(host); host == "" || host == "localhost" || (ip != nil && ip.IsUnspecified()) {
		host = "127.0.0.1"
	}
	return "http://" + net.JoinHostPort(host, port) + "/healthz"
}

func probe(url string) error {
	client := &http.Client{
		Timeout:       3 * time.Second,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}
	resp, err := client.Get(url)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	body, _ := io.ReadAll(io.LimitReader(resp.Body, 1024))
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("unexpected status %d", resp.StatusCode)
	}
	if !strings.Contains(string(body), `"status":"ok"`) {
		return errors.New("unexpected health response")
	}
	return nil
}
