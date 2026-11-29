package server

import (
	"bytes"
	"encoding/json"
	"errors"
	"math"
	"net/http"
	"strconv"
	"time"

	"github.com/Aulteran/homelab-docs/waqt/internal/config"
	"github.com/Aulteran/homelab-docs/waqt/internal/hijri"
	"github.com/Aulteran/homelab-docs/waqt/internal/prayer"
	"github.com/Aulteran/homelab-docs/waqt/internal/schedule"
	"github.com/Aulteran/homelab-docs/waqt/internal/version"
)

// maxQueryBytes bounds the raw query string any API route will look at.
const maxQueryBytes = 256

// HijriDate is the Hijri part of a DayResponse.
type HijriDate struct {
	Day       int    `json:"day"`
	Month     int    `json:"month"`
	MonthName string `json:"month_name"`
	Year      int    `json:"year"`
	Formatted string `json:"formatted"`
}

// LocationInfo is the location part of a DayResponse.
type LocationInfo struct {
	Name      string  `json:"name"`
	Latitude  float64 `json:"latitude"`
	Longitude float64 `json:"longitude"`
	Timezone  string  `json:"timezone"`
}

// Timings holds every computed time as RFC 3339, rounded to the minute.
type Timings struct {
	Imsak    string `json:"imsak"`
	Fajr     string `json:"fajr"`
	Sunrise  string `json:"sunrise"`
	Dhuhr    string `json:"dhuhr"`
	Asr      string `json:"asr"`
	Sunset   string `json:"sunset"`
	Maghrib  string `json:"maghrib"`
	Isha     string `json:"isha"`
	Midnight string `json:"midnight"`
}

// DayResponse is the JSON shape of one day of prayer times. It is shared by
// the HTTP API and the `waqt times -json` command.
type DayResponse struct {
	Date     string       `json:"date"`
	Hijri    HijriDate    `json:"hijri"`
	Location LocationInfo `json:"location"`
	Method   string       `json:"method"`
	Asr      string       `json:"asr"`
	Timings  Timings      `json:"timings"`
}

// BuildDay computes the DayResponse for date d.
func BuildDay(cfg *config.Config, svc *schedule.Service, d prayer.Date) (DayResponse, error) {
	t, err := svc.Day(d)
	if err != nil {
		return DayResponse{}, err
	}
	h := svc.Hijri(d)
	at := func(p prayer.Prayer) string { return prayer.RoundMinute(t.Get(p)).Format(time.RFC3339) }
	return DayResponse{
		Date: d.String(),
		Hijri: HijriDate{
			Day: h.Day, Month: h.Month, MonthName: hijri.MonthName(h.Month),
			Year: h.Year, Formatted: h.String(),
		},
		Location: LocationInfo{
			Name: cfg.LocationName, Latitude: roundCoord(cfg.Latitude, cfg.APICoordDecimals),
			Longitude: roundCoord(cfg.Longitude, cfg.APICoordDecimals), Timezone: cfg.Timezone,
		},
		Method: cfg.Method,
		Asr:    cfg.Asr,
		Timings: Timings{
			Imsak: at(prayer.Imsak), Fajr: at(prayer.Fajr), Sunrise: at(prayer.Sunrise),
			Dhuhr: at(prayer.Dhuhr), Asr: at(prayer.Asr), Sunset: at(prayer.Sunset),
			Maghrib: at(prayer.Maghrib), Isha: at(prayer.Isha), Midnight: at(prayer.Midnight),
		},
	}, nil
}

// MonthResponse is the JSON shape of /api/v1/month.
type MonthResponse struct {
	Year  int           `json:"year"`
	Month int           `json:"month"`
	Days  []DayResponse `json:"days"`
}

// PrayerRef names a prayer occurrence.
type PrayerRef struct {
	Prayer string `json:"prayer"`
	Time   string `json:"time"`
}

// NextResponse is the JSON shape of /api/v1/next.
type NextResponse struct {
	Prayer           string     `json:"prayer"`
	Time             string     `json:"time"`
	SecondsRemaining int64      `json:"seconds_remaining"`
	Previous         *PrayerRef `json:"previous,omitempty"`
}

// writeJSON encodes v into a buffer first so an encoding failure can still
// produce a clean 500.
func writeJSON(w http.ResponseWriter, status int, v any) {
	var buf bytes.Buffer
	if err := json.NewEncoder(&buf).Encode(v); err != nil {
		status = http.StatusInternalServerError
		buf.Reset()
		buf.WriteString(`{"error":"internal error"}` + "\n")
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_, _ = w.Write(buf.Bytes())
}

func writeError(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]string{"error": msg})
}

// queryOK rejects over-long query strings before any parsing.
func queryOK(w http.ResponseWriter, r *http.Request) bool {
	if len(r.URL.RawQuery) > maxQueryBytes {
		writeError(w, http.StatusBadRequest, "query string too long")
		return false
	}
	return true
}

// computeError maps an engine error to an HTTP response. Details of
// unexpected errors are logged, never sent to the client.
func (a *app) computeError(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, prayer.ErrPolar), errors.Is(err, prayer.ErrNoTwilight):
		writeError(w, http.StatusUnprocessableEntity, err.Error())
	default:
		a.log.Error("compute failed", "err", err)
		writeError(w, http.StatusInternalServerError, "internal error")
	}
}

func (a *app) registerAPI() {
	a.mux.HandleFunc("GET /api/v1/today", a.handleToday)
	a.mux.HandleFunc("GET /api/v1/times", a.handleTimes)
	a.mux.HandleFunc("GET /api/v1/month", a.handleMonth)
	a.mux.HandleFunc("GET /api/v1/next", a.handleNext)
}

func (a *app) handleToday(w http.ResponseWriter, r *http.Request) {
	date := prayer.DateOf(a.now().In(a.svc.TZ()))
	day, err := BuildDay(a.cfg, a.svc, date)
	if err != nil {
		a.computeError(w, err)
		return
	}
	w.Header().Set("Cache-Control", "no-cache")
	writeJSON(w, http.StatusOK, day)
}

func (a *app) handleTimes(w http.ResponseWriter, r *http.Request) {
	if !queryOK(w, r) {
		return
	}
	s := r.URL.Query().Get("date")
	if s == "" {
		writeError(w, http.StatusBadRequest, "date is required (YYYY-MM-DD)")
		return
	}
	date, err := prayer.ParseDate(s)
	if err != nil {
		writeError(w, http.StatusBadRequest, "date must be YYYY-MM-DD with a year from 1900 to 2200")
		return
	}
	day, err := BuildDay(a.cfg, a.svc, date)
	if err != nil {
		a.computeError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, day)
}

// intParam parses a required decimal integer query parameter in [lo, hi].
func intParam(r *http.Request, name string, lo, hi int) (int, bool) {
	v, err := strconv.Atoi(r.URL.Query().Get(name))
	if err != nil || v < lo || v > hi {
		return 0, false
	}
	return v, true
}

func (a *app) handleMonth(w http.ResponseWriter, r *http.Request) {
	if !queryOK(w, r) {
		return
	}
	year, ok := intParam(r, "year", 1900, 2200)
	if !ok {
		writeError(w, http.StatusBadRequest, "year is required and must be between 1900 and 2200")
		return
	}
	month, ok := intParam(r, "month", 1, 12)
	if !ok {
		writeError(w, http.StatusBadRequest, "month is required and must be between 1 and 12")
		return
	}
	first := prayer.Date{Year: year, Month: time.Month(month), Day: 1}
	n := time.Date(year, time.Month(month)+1, 0, 0, 0, 0, 0, time.UTC).Day()
	out := MonthResponse{Year: year, Month: month, Days: make([]DayResponse, 0, n)}
	for i := 0; i < n; i++ {
		day, err := BuildDay(a.cfg, a.svc, first.AddDays(i))
		if err != nil {
			a.computeError(w, err)
			return
		}
		out.Days = append(out.Days, day)
	}
	writeJSON(w, http.StatusOK, out)
}

func (a *app) handleNext(w http.ResponseWriter, r *http.Request) {
	now := a.now()
	next, err := a.svc.Next(now, prayer.Obligatory)
	if err != nil {
		a.computeError(w, err)
		return
	}
	remaining := int64(next.Time.Sub(now) / time.Second)
	if remaining < 0 {
		remaining = 0
	}
	resp := NextResponse{
		Prayer:           next.Prayer.String(),
		Time:             next.Time.Format(time.RFC3339),
		SecondsRemaining: remaining,
	}
	if prev, err := a.svc.Previous(now, prayer.Obligatory); err == nil {
		resp.Previous = &PrayerRef{Prayer: prev.Prayer.String(), Time: prev.Time.Format(time.RFC3339)}
	}
	a.metrics.SetNext(resp.Prayer, next.Time.Unix())
	w.Header().Set("Cache-Control", "no-cache")
	writeJSON(w, http.StatusOK, resp)
}

func (a *app) handleHealth(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	writeJSON(w, http.StatusOK, map[string]string{"status": "ok", "version": version.Version})
}

// handleFallback answers everything no other pattern claimed: 405 for
// methods other than GET/HEAD, JSON 404 otherwise. Later phases register
// more specific patterns (for example "GET /{$}"), which win over this one.
func (a *app) handleFallback(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet && r.Method != http.MethodHead {
		w.Header().Set("Allow", "GET, HEAD")
		writeError(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	writeError(w, http.StatusNotFound, "not found")
}

// roundCoord rounds a coordinate to decimals places (0..6) so the API never
// reveals the exact observer position. Negative zero is normalised.
func roundCoord(v float64, decimals int) float64 {
	if decimals < 0 {
		decimals = 0
	}
	if decimals > 6 {
		decimals = 6
	}
	p := math.Pow(10, float64(decimals))
	r := math.Round(v*p) / p
	if r == 0 {
		return 0
	}
	return r
}
