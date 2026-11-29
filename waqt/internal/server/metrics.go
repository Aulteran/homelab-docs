package server

import (
	"bytes"
	"fmt"
	"net/http"
	"runtime"
	"sort"
	"strings"
	"sync"

	"github.com/Aulteran/homelab-docs/waqt/internal/prayer"
	"github.com/Aulteran/homelab-docs/waqt/internal/version"
)

// Metrics collects the Prometheus counters and gauges Waqt exposes. Every
// label has a bounded value set. The zero value is not usable; use
// NewMetrics. It is safe for concurrent use.
type Metrics struct {
	mu        sync.Mutex
	requests  map[[2]string]uint64 // route, code
	notifs    map[[2]string]uint64 // channel, result
	nextName  string
	nextStamp int64
}

// NewMetrics returns an empty collector.
func NewMetrics() *Metrics {
	return &Metrics{requests: map[[2]string]uint64{}, notifs: map[[2]string]uint64{}}
}

// ObserveRequest counts one finished request. route is the mux pattern.
func (m *Metrics) ObserveRequest(route string, code int) {
	if route == "" {
		route = "unmatched"
	}
	m.mu.Lock()
	m.requests[[2]string{route, fmt.Sprint(code)}]++
	m.mu.Unlock()
}

// IncNotification counts one notification attempt (used by the notifier).
func (m *Metrics) IncNotification(channel, result string) {
	m.mu.Lock()
	m.notifs[[2]string{channel, result}]++
	m.mu.Unlock()
}

// SetNext records the next prayer and its Unix time.
func (m *Metrics) SetNext(name string, unix int64) {
	m.mu.Lock()
	m.nextName, m.nextStamp = name, unix
	m.mu.Unlock()
}

func escapeLabel(s string) string {
	return strings.NewReplacer(`\`, `\\`, `"`, `\"`, "\n", `\n`).Replace(s)
}

// Render writes the text exposition format, version 0.0.4.
func (m *Metrics) Render() []byte {
	m.mu.Lock()
	defer m.mu.Unlock()
	var b bytes.Buffer

	b.WriteString("# HELP waqt_build_info Build information.\n# TYPE waqt_build_info gauge\n")
	fmt.Fprintf(&b, "waqt_build_info{version=%q,goversion=%q} 1\n", escapeLabel(version.Version), runtime.Version())

	b.WriteString("# HELP waqt_http_requests_total HTTP requests by route pattern and status code.\n")
	b.WriteString("# TYPE waqt_http_requests_total counter\n")
	for _, k := range sortedKeys(m.requests) {
		fmt.Fprintf(&b, "waqt_http_requests_total{route=\"%s\",code=\"%s\"} %d\n",
			escapeLabel(k[0]), escapeLabel(k[1]), m.requests[k])
	}

	b.WriteString("# HELP waqt_next_prayer_timestamp_seconds Unix time of the next prayer.\n")
	b.WriteString("# TYPE waqt_next_prayer_timestamp_seconds gauge\n")
	if m.nextName != "" {
		fmt.Fprintf(&b, "waqt_next_prayer_timestamp_seconds{prayer=\"%s\"} %d\n", escapeLabel(m.nextName), m.nextStamp)
	}

	b.WriteString("# HELP waqt_notifications_total Notification attempts by channel and result.\n")
	b.WriteString("# TYPE waqt_notifications_total counter\n")
	for _, k := range sortedKeys(m.notifs) {
		fmt.Fprintf(&b, "waqt_notifications_total{channel=\"%s\",result=\"%s\"} %d\n",
			escapeLabel(k[0]), escapeLabel(k[1]), m.notifs[k])
	}
	return b.Bytes()
}

func sortedKeys(m map[[2]string]uint64) [][2]string {
	keys := make([][2]string, 0, len(m))
	for k := range m {
		keys = append(keys, k)
	}
	sort.Slice(keys, func(i, j int) bool {
		if keys[i][0] != keys[j][0] {
			return keys[i][0] < keys[j][0]
		}
		return keys[i][1] < keys[j][1]
	})
	return keys
}

// handleMetrics refreshes the next-prayer gauge, then renders.
func (a *app) handleMetrics(w http.ResponseWriter, r *http.Request) {
	if next, err := a.svc.Next(a.now(), prayer.Obligatory); err == nil {
		a.metrics.SetNext(next.Prayer.String(), next.Time.Unix())
	}
	w.Header().Set("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	_, _ = w.Write(a.metrics.Render())
}
