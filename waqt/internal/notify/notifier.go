// Package notify delivers prayer-time notifications to ntfy, Discord and
// generic webhook targets, and schedules them from a schedule.Service.
//
// Notification URLs and tokens are secrets (an ntfy topic URL or a Discord
// webhook URL is effectively a password). Nothing in this package logs them,
// and every error returned from a Notifier is scrubbed so that it never
// contains a URL, host name or token: Go's *url.Error embeds the full URL.
package notify

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"strings"
	"time"
	"unicode"

	"github.com/Aulteran/homelab-docs/waqt/internal/prayer"
)

const (
	sendTimeout  = 10 * time.Second
	maxBodyRead  = 4 << 10 // bytes of a response body ever read
	maxRateWait  = 30 * time.Second
	userAgentStr = "waqt"
)

// retryDelays are the waits before the first and second retry.
var retryDelays = []time.Duration{1 * time.Second, 3 * time.Second}

// Message is one notification.
type Message struct {
	Title, Body   string
	Prayer        prayer.Prayer
	Time          time.Time
	MinutesBefore int
	Location      string
	Hijri         string
}

// Delivery is at least once: a network error or 5xx response is retried, and
// the failed attempt may still have reached the target, so a notification can
// occasionally arrive twice.

// Notifier delivers a Message to one channel. Send errors never contain
// URLs or tokens.
type Notifier interface {
	Name() string
	Send(ctx context.Context, m Message) error
}

// NewHTTPClient returns a client with a 10 second timeout that never follows
// redirects (a redirect could leak a bearer token to another host).
func NewHTTPClient() *http.Client {
	return &http.Client{
		Timeout:       sendTimeout,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}
}

// base holds what every channel shares.
type base struct {
	client *http.Client
	delays []time.Duration
}

func newBase(c *http.Client) base {
	if c == nil {
		c = NewHTTPClient()
	} else {
		// Never follow redirects, whatever the caller configured.
		cc := *c
		cc.CheckRedirect = func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }
		c = &cc
	}
	return base{client: c, delays: retryDelays}
}

// statusError reports an unexpected HTTP status (no URL, no body).
type statusError struct{ code int }

func (e *statusError) Error() string { return fmt.Sprintf("unexpected HTTP status %d", e.code) }

// waitError asks the retry loop to wait a specific time (HTTP 429).
type waitError struct {
	d   time.Duration
	err error
}

func (e *waitError) Error() string { return e.err.Error() }
func (e *waitError) Unwrap() error { return e.err }

// scrub converts a transport error to one that carries no URL or host.
func scrub(err error) error {
	switch {
	case err == nil:
		return nil
	case errors.Is(err, context.Canceled):
		return context.Canceled
	case errors.Is(err, context.DeadlineExceeded):
		return errors.New("request timed out")
	}
	var ne net.Error
	if errors.As(err, &ne) && ne.Timeout() {
		return errors.New("request timed out")
	}
	var dns *net.DNSError
	if errors.As(err, &dns) {
		return errors.New("DNS lookup failed")
	}
	return errors.New("network request failed")
}

// post performs one POST. It returns the status code and at most maxBodyRead
// bytes of the response body. Errors are scrubbed.
func (b base) post(ctx context.Context, url string, h http.Header, body []byte) (int, []byte, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, url, strings.NewReader(string(body)))
	if err != nil {
		return 0, nil, errors.New("invalid notification URL")
	}
	for k, v := range h {
		req.Header[k] = v
	}
	req.Header.Set("User-Agent", userAgentStr)
	resp, err := b.client.Do(req)
	if err != nil {
		return 0, nil, scrub(err)
	}
	defer resp.Body.Close()
	data, _ := io.ReadAll(io.LimitReader(resp.Body, maxBodyRead))
	// Drain a bounded remainder so the connection can be reused.
	_, _ = io.Copy(io.Discard, io.LimitReader(resp.Body, maxBodyRead))
	return resp.StatusCode, data, nil
}

// withRetry runs fn up to len(delays)+1 times. fn reports whether its error
// is retryable (network failure or 5xx).
func (b base) withRetry(ctx context.Context, fn func() (retry bool, err error)) error {
	for i := 0; ; i++ {
		retry, err := fn()
		if err == nil {
			return nil
		}
		if !retry || i >= len(b.delays) || ctx.Err() != nil {
			return err
		}
		d := b.delays[i]
		var we *waitError
		if errors.As(err, &we) {
			d = we.d
		}
		if err := sleepCtx(ctx, d); err != nil {
			return err
		}
	}
}

func sleepCtx(ctx context.Context, d time.Duration) error {
	t := time.NewTimer(d)
	defer t.Stop()
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-t.C:
		return nil
	}
}

// classify turns a status into (retryable, error).
func classify(code int) (bool, error) {
	switch {
	case code >= 200 && code < 300:
		return false, nil
	case code >= 500:
		return true, &statusError{code}
	default:
		return false, &statusError{code}
	}
}

// headerSafe strips control characters from a header value.
func headerSafe(s string) string {
	return strings.Map(func(r rune) rune {
		if unicode.IsControl(r) {
			return -1
		}
		return r
	}, s)
}
