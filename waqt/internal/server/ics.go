package server

import (
	"bytes"
	"crypto/sha256"
	"crypto/subtle"
	"errors"
	"net/http"
	"strconv"

	"github.com/Aulteran/homelab-docs/waqt/internal/ics"
	"github.com/Aulteran/homelab-docs/waqt/internal/prayer"
)

// registerICS registers the iCalendar feed.
func (a *app) registerICS() {
	a.mux.HandleFunc("GET /calendar.ics", a.handleICS)
}

// tokenMatches compares the presented token with the configured one in
// constant time. Both sides are hashed first so the comparison also does not
// leak the configured token's length.
func tokenMatches(got, want string) bool {
	g := sha256.Sum256([]byte(got))
	w := sha256.Sum256([]byte(want))
	return subtle.ConstantTimeCompare(g[:], w[:]) == 1
}

func (a *app) handleICS(w http.ResponseWriter, r *http.Request) {
	if !queryOK(w, r) {
		return
	}
	q := r.URL.Query()
	if a.cfg.ICSTokenRequired() && !tokenMatches(q.Get("token"), a.cfg.ICSToken) {
		w.Header().Set("WWW-Authenticate", `Bearer realm="waqt"`)
		writeError(w, http.StatusUnauthorized, "missing or invalid token")
		return
	}

	days := a.cfg.ICSDays
	if s := q.Get("days"); s != "" {
		n, err := strconv.Atoi(s)
		if err != nil || n < 1 || n > a.cfg.ICSDays {
			writeError(w, http.StatusBadRequest, "days must be a whole number between 1 and "+strconv.Itoa(a.cfg.ICSDays))
			return
		}
		days = n
	}

	now := a.now()
	first := prayer.DateOf(now.In(a.svc.TZ()))
	times := make([]prayer.Times, 0, days)
	for i := 0; i < days; i++ {
		t, err := a.svc.Day(first.AddDays(i))
		if err != nil {
			if errors.Is(err, prayer.ErrPolar) || errors.Is(err, prayer.ErrNoTwilight) {
				continue // no sensible times that day; leave a gap
			}
			a.computeError(w, err)
			return
		}
		times = append(times, t)
	}

	name := "Prayer Times"
	if a.cfg.LocationName != "" {
		name += " - " + a.cfg.LocationName
	}
	var buf bytes.Buffer
	err := ics.Write(&buf, times, ics.Options{
		Name:         name,
		Prayers:      a.cfg.ICSPrayerSet(),
		EventMinutes: a.cfg.ICSEventMinutes,
		AlarmMinutes: a.cfg.ICSAlarmMinutes,
		UIDSeed:      icsSeed(a),
		TZ:           a.svc.TZ(),
		Now:          now,
	})
	if err != nil {
		a.log.Error("ics write failed", "err", err)
		writeError(w, http.StatusInternalServerError, "internal error")
		return
	}
	h := w.Header()
	h.Set("Content-Type", "text/calendar; charset=utf-8")
	h.Set("Content-Disposition", `inline; filename="waqt.ics"`)
	h.Set("Cache-Control", "private, no-cache")
	_, _ = w.Write(buf.Bytes())
}

// icsSeed is the stable per-installation UID seed: lat|lng|method|asr.
func icsSeed(a *app) string {
	// Rounded to 2 decimals so the UIDs (a hash of this seed) cannot be
	// brute-forced back to the exact coordinates.
	f := func(v float64) string { return strconv.FormatFloat(roundCoord(v, 2), 'f', 2, 64) }
	return f(a.cfg.Latitude) + "|" + f(a.cfg.Longitude) + "|" + a.cfg.Method + "|" + a.cfg.Asr
}
