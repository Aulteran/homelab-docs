package server

import (
	"bytes"
	"fmt"
	"html/template"
	"net/http"
	"strings"
	"time"

	"github.com/Aulteran/homelab-docs/waqt/internal/prayer"
)

// registerWidget registers the Glance extension widget.
func (a *app) registerWidget() {
	a.mux.HandleFunc("GET /widget", a.handleWidget)
}

// widgetRow is one line of the widget's prayer list.
type widgetRow struct {
	Name string
	Time string
	Next bool
}

// widgetData feeds widgetTmpl. All fields are escaped by html/template.
type widgetData struct {
	Location  string
	Hijri     string
	NextName  string
	Remaining string
	Rows      []widgetRow
}

// The markup uses only Glance's built-in utility classes (list, list-gap-10,
// color-highlight, color-subdue, size-h3/size-h4, flex, justify-between) and
// contains no JavaScript.
var widgetTmpl = template.Must(template.New("widget").Parse(`{{if .Location}}<div class="size-h4 color-subdue">{{.Location}}</div>
{{end}}<div class="size-h4 color-subdue">{{.Hijri}}</div>
<div class="margin-block-10"><span class="color-highlight size-h3">{{.NextName}}</span> <span class="color-subdue">{{.Remaining}}</span></div>
<ul class="list list-gap-10">
{{range .Rows}}<li class="flex justify-between{{if .Next}} color-highlight{{else}} color-subdue{{end}}"><span>{{.Name}}</span><span>{{.Time}}</span></li>
{{end}}</ul>
`))

// widgetErrTmpl is shown when times cannot be computed (for example polar days).
var widgetErrTmpl = template.Must(template.New("widget-err").Parse(
	`<div class="color-negative">{{.}}</div>` + "\n"))

// formatRemaining renders d as "in 1h 23m" ("in 12m", "in <1m").
func formatRemaining(d time.Duration) string {
	if d < time.Minute {
		return "in <1m"
	}
	m := int(d / time.Minute)
	if m < 60 {
		return fmt.Sprintf("in %dm", m)
	}
	return fmt.Sprintf("in %dh %dm", m/60, m%60)
}

func titleCase(s string) string {
	if s == "" {
		return s
	}
	return strings.ToUpper(s[:1]) + s[1:]
}

func (a *app) handleWidget(w http.ResponseWriter, r *http.Request) {
	// Header names follow Glance's extension widget contract. The Glance docs
	// could not be fetched while building this phase, so these are assumed
	// from the project plan: Widget-Title and Widget-Content-Type: html.
	h := w.Header()
	h.Set("Widget-Title", a.cfg.WidgetTitle)
	h.Set("Widget-Content-Type", "html")
	h.Set("Content-Type", "text/html; charset=utf-8")

	now := a.now()
	tz := a.svc.TZ()
	date := prayer.DateOf(now.In(tz))

	var buf bytes.Buffer
	t, err := a.svc.Day(date)
	next, nerr := a.svc.Next(now, prayer.Obligatory)
	if err != nil || nerr != nil {
		h.Set("Cache-Control", "max-age=60")
		_ = widgetErrTmpl.Execute(&buf, "Prayer times are unavailable for this date and location.")
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write(buf.Bytes())
		return
	}

	d := widgetData{
		Location:  a.cfg.LocationName,
		Hijri:     a.svc.Hijri(date).String(),
		NextName:  titleCase(next.Prayer.String()),
		Remaining: formatRemaining(next.Time.Sub(now)),
	}
	for _, p := range []prayer.Prayer{prayer.Fajr, prayer.Sunrise, prayer.Dhuhr, prayer.Asr, prayer.Maghrib, prayer.Isha} {
		d.Rows = append(d.Rows, widgetRow{
			Name: titleCase(p.String()),
			Time: prayer.RoundMinute(t.Get(p)).In(tz).Format("15:04"),
			Next: p == next.Prayer,
		})
	}
	if err := widgetTmpl.Execute(&buf, d); err != nil {
		a.log.Error("widget render failed", "err", err)
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	h.Set("Cache-Control", "max-age=60")
	_, _ = w.Write(buf.Bytes())
}
