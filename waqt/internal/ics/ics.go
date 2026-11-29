// Package ics writes prayer times as an RFC 5545 iCalendar feed.
package ics

import (
	"bufio"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"io"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/Aulteran/homelab-docs/waqt/internal/prayer"
)

// maxOctets is the RFC 5545 content line limit, excluding the CRLF.
const maxOctets = 75

// defaultName is the calendar name used when Options.Name is empty.
const defaultName = "Prayer Times"

// Options controls the generated calendar.
type Options struct {
	Name         string          // X-WR-CALNAME; defaults to "Prayer Times"
	Prayers      []prayer.Prayer // which times become events, in output order
	EventMinutes int             // event length; values < 1 become 10
	AlarmMinutes []int           // one VALARM per entry, minutes before the event (0 = at start)
	UIDSeed      string          // stable per-installation seed, e.g. "lat|lng|method|asr" with coordinates rounded
	TZ           *time.Location  // X-WR-TIMEZONE; defaults to the first day's zone, else UTC
	Now          time.Time       // DTSTAMP; the zero value uses the current time
}

// Write writes days as a VCALENDAR to w. Times are rounded to the minute and
// emitted in UTC. Output is deterministic for a given input and Options.Now.
func Write(w io.Writer, days []prayer.Times, o Options) error {
	if o.EventMinutes < 1 {
		o.EventMinutes = 10
	}
	if o.Name == "" {
		o.Name = defaultName
	}
	now := o.Now
	if now.IsZero() {
		now = time.Now()
	}
	stamp := now.UTC().Format(utcLayout)
	seed := sha256.Sum256([]byte(o.UIDSeed))
	seedHex := hex.EncodeToString(seed[:])[:12]

	tz := "UTC"
	if o.TZ != nil {
		tz = o.TZ.String()
	} else if len(days) > 0 && days[0].Fajr.Location() != nil {
		tz = days[0].Fajr.Location().String()
	}

	bw := bufio.NewWriter(w)
	line := func(s string) { writeFolded(bw, s) }

	line("BEGIN:VCALENDAR")
	line("VERSION:2.0")
	line("PRODID:-//Waqt//EN")
	line("CALSCALE:GREGORIAN")
	line("METHOD:PUBLISH")
	line("X-WR-CALNAME:" + escapeText(o.Name))
	line("X-WR-TIMEZONE:" + escapeText(tz))
	line("REFRESH-INTERVAL;VALUE=DURATION:PT12H")
	line("X-PUBLISHED-TTL:PT12H")

	for _, d := range days {
		for _, p := range o.Prayers {
			t := d.Get(p)
			if t.IsZero() {
				continue
			}
			start := prayer.RoundMinute(t).UTC()
			end := start.Add(time.Duration(o.EventMinutes) * time.Minute)
			summary := strings.ToUpper(p.String()[:1]) + p.String()[1:]
			line("BEGIN:VEVENT")
			line(fmt.Sprintf("UID:%04d%02d%02d-%s-%s@waqt", d.Date.Year, int(d.Date.Month), d.Date.Day, p, seedHex))
			line("DTSTAMP:" + stamp)
			line("DTSTART:" + start.Format(utcLayout))
			line("DTEND:" + end.Format(utcLayout))
			line("SUMMARY:" + escapeText(summary))
			line("TRANSP:TRANSPARENT")
			for _, m := range o.AlarmMinutes {
				line("BEGIN:VALARM")
				line("ACTION:DISPLAY")
				line("DESCRIPTION:" + escapeText(summary))
				line(fmt.Sprintf("TRIGGER:-PT%dM", m))
				line("END:VALARM")
			}
			line("END:VEVENT")
		}
	}
	line("END:VCALENDAR")
	return bw.Flush()
}

const utcLayout = "20060102T150405Z"

// escapeText escapes a TEXT value: backslash, semicolon, comma and newlines.
// Other control characters are dropped.
func escapeText(s string) string {
	var b strings.Builder
	for i := 0; i < len(s); {
		r, n := utf8.DecodeRuneInString(s[i:])
		i += n
		switch {
		case r == utf8.RuneError && n == 1:
			b.WriteRune('�')
		case r == '\\':
			b.WriteString(`\\`)
		case r == ';':
			b.WriteString(`\;`)
		case r == ',':
			b.WriteString(`\,`)
		case r == '\r':
			if i < len(s) && s[i] == '\n' {
				i++
			}
			b.WriteString(`\n`)
		case r == '\n':
			b.WriteString(`\n`)
		case r < 0x20 || r == 0x7f:
			// dropped
		default:
			b.WriteRune(r)
		}
	}
	return b.String()
}

// writeFolded writes s followed by CRLF, folding so that no physical line
// exceeds 75 octets. Continuation lines begin with one space (which counts
// toward the limit). Folding never splits a UTF-8 sequence.
func writeFolded(w *bufio.Writer, s string) {
	limit := maxOctets
	for len(s) > limit {
		cut := limit
		for cut > 0 && !utf8.RuneStart(s[cut]) {
			cut--
		}
		if cut == 0 { // cannot happen for valid limits, but never loop forever
			cut = limit
		}
		w.WriteString(s[:cut])
		w.WriteString("\r\n ")
		s = s[cut:]
		limit = maxOctets - 1
	}
	w.WriteString(s)
	w.WriteString("\r\n")
}
