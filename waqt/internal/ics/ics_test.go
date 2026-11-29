package ics

import (
	"bytes"
	"flag"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
	"unicode/utf8"

	"github.com/Aulteran/homelab-docs/waqt/internal/prayer"
)

var update = flag.Bool("update", false, "regenerate golden files")

var stamp = time.Date(2026, 3, 20, 9, 30, 0, 0, time.UTC)

func fixtureDays(t *testing.T) []prayer.Times {
	t.Helper()
	tz, err := time.LoadLocation("Asia/Riyadh")
	if err != nil {
		t.Fatal(err)
	}
	mk := func(d prayer.Date, hm [5][2]int) prayer.Times {
		at := func(i int) time.Time {
			return time.Date(d.Year, d.Month, d.Day, hm[i][0], hm[i][1], 29, 0, tz) // seconds exercise rounding
		}
		return prayer.Times{Date: d, Fajr: at(0), Dhuhr: at(1), Asr: at(2), Maghrib: at(3), Isha: at(4)}
	}
	d1 := prayer.Date{Year: 2026, Month: 3, Day: 20}
	return []prayer.Times{
		mk(d1, [5][2]int{{4, 58}, {12, 22}, {15, 41}, {18, 30}, {19, 48}}),
		mk(d1.AddDays(1), [5][2]int{{4, 57}, {12, 21}, {15, 41}, {18, 30}, {19, 48}}),
	}
}

func golden(t *testing.T, name string, o Options) {
	t.Helper()
	var buf bytes.Buffer
	if err := Write(&buf, fixtureDays(t), o); err != nil {
		t.Fatal(err)
	}
	path := filepath.Join("..", "..", "testdata", "golden", name)
	if *update {
		if err := os.WriteFile(path, buf.Bytes(), 0o644); err != nil {
			t.Fatal(err)
		}
		return
	}
	want, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("%v (run go test ./internal/ics -update)", err)
	}
	if !bytes.Equal(buf.Bytes(), want) {
		t.Errorf("output differs from %s (run go test ./internal/ics -update to regenerate)\n--- got ---\n%s\n--- want ---\n%s", path, buf.String(), want)
	}
	checkLines(t, buf.String())
}

func TestGoldenBasic(t *testing.T) {
	golden(t, "basic.ics", Options{
		Name: "Prayer Times - Mecca", Prayers: []prayer.Prayer{prayer.Fajr, prayer.Dhuhr, prayer.Asr, prayer.Maghrib, prayer.Isha},
		EventMinutes: 10, UIDSeed: "21.42|39.83|umm_al_qura|standard", Now: stamp,
	})
}

func TestGoldenAlarms(t *testing.T) {
	golden(t, "alarms.ics", Options{
		Name: "Prayer Times - Mecca", Prayers: []prayer.Prayer{prayer.Fajr, prayer.Maghrib},
		EventMinutes: 15, AlarmMinutes: []int{10, 0}, UIDSeed: "21.42|39.83|umm_al_qura|standard", Now: stamp,
	})
}

// checkLines asserts CRLF endings, the 75 octet limit and valid UTF-8.
func checkLines(t *testing.T, s string) {
	t.Helper()
	if !strings.HasSuffix(s, "\r\n") {
		t.Error("output does not end with CRLF")
	}
	if strings.Contains(strings.ReplaceAll(s, "\r\n", ""), "\n") || strings.Contains(strings.ReplaceAll(s, "\r\n", ""), "\r") {
		t.Error("bare CR or LF in output")
	}
	for i, l := range strings.Split(strings.TrimSuffix(s, "\r\n"), "\r\n") {
		if len(l) > 75 {
			t.Errorf("line %d is %d octets: %q", i+1, len(l), l)
		}
		if !utf8.ValidString(l) {
			t.Errorf("line %d is not valid UTF-8: %q", i+1, l)
		}
	}
}

func TestLongMultibyteNameFoldsSafely(t *testing.T) {
	for _, name := range []string{
		strings.Repeat("مواقيت الصلاة ", 12),
		strings.Repeat("日本語🕌", 30),
		strings.Repeat("é", 200),
	} {
		var buf bytes.Buffer
		err := Write(&buf, fixtureDays(t), Options{Name: name, Prayers: []prayer.Prayer{prayer.Fajr}, Now: stamp})
		if err != nil {
			t.Fatal(err)
		}
		out := buf.String()
		checkLines(t, out)
		// Unfold and compare.
		unfolded := strings.ReplaceAll(out, "\r\n ", "")
		want := "X-WR-CALNAME:" + escapeText(name) + "\r\n"
		if !strings.Contains(unfolded, want) {
			t.Errorf("unfolded name mismatch for %q", name)
		}
		for _, l := range strings.Split(out, "\r\n") {
			if strings.HasPrefix(l, " ") && len(l) > 75 {
				t.Errorf("continuation too long: %d", len(l))
			}
		}
	}
}

func TestEscapeText(t *testing.T) {
	got := escapeText("a\\b;c,d\ne\r\nf\rg\x01h")
	want := `a\\b\;c\,d\ne\nf\ngh`
	if got != want {
		t.Errorf("got %q want %q", got, want)
	}
}

func TestEventShape(t *testing.T) {
	var buf bytes.Buffer
	if err := Write(&buf, fixtureDays(t), Options{
		Prayers: []prayer.Prayer{prayer.Fajr}, EventMinutes: 10, AlarmMinutes: []int{5},
		UIDSeed: "seed", Now: stamp,
	}); err != nil {
		t.Fatal(err)
	}
	out := buf.String()
	for _, want := range []string{
		"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Waqt//EN\r\n",
		"CALSCALE:GREGORIAN\r\n",
		"X-WR-CALNAME:Prayer Times\r\n",
		"X-WR-TIMEZONE:Asia/Riyadh\r\n",
		"REFRESH-INTERVAL;VALUE=DURATION:PT12H\r\n",
		"X-PUBLISHED-TTL:PT12H\r\n",
		"DTSTAMP:20260320T093000Z\r\n",
		"DTSTART:20260320T015800Z\r\n", // 04:58:29 +03 rounds to 04:58
		"DTEND:20260320T020800Z\r\n",
		"SUMMARY:Fajr\r\n",
		"TRIGGER:-PT5M\r\n",
		"END:VCALENDAR\r\n",
	} {
		if !strings.Contains(out, want) {
			t.Errorf("missing %q in:\n%s", want, out)
		}
	}
	if n := strings.Count(out, "BEGIN:VEVENT"); n != 2 {
		t.Errorf("events = %d, want 2", n)
	}
}

func TestUIDStableAndSeeded(t *testing.T) {
	gen := func(seed string) string {
		var buf bytes.Buffer
		_ = Write(&buf, fixtureDays(t), Options{Prayers: []prayer.Prayer{prayer.Isha}, UIDSeed: seed, Now: stamp})
		return buf.String()
	}
	a, a2, b := gen("x"), gen("x"), gen("y")
	if a != a2 {
		t.Error("output not deterministic")
	}
	uid := func(s string) string {
		for _, l := range strings.Split(s, "\r\n") {
			if strings.HasPrefix(l, "UID:") {
				return l
			}
		}
		return ""
	}
	if uid(a) != uid(a2) || uid(a) == uid(b) {
		t.Errorf("uids: %q %q", uid(a), uid(b))
	}
	if !strings.HasPrefix(uid(a), "UID:20260320-isha-") || !strings.HasSuffix(uid(a), "@waqt") || len(uid(a)) != len("UID:20260320-isha-")+12+len("@waqt") {
		t.Errorf("uid format: %q", uid(a))
	}
}

func TestTimezoneOptionWinsOverFirstDay(t *testing.T) {
	oslo, err := time.LoadLocation("Europe/Oslo")
	if err != nil {
		t.Fatal(err)
	}
	// A polar first day has no times, so days[0] carries no zone.
	var buf bytes.Buffer
	if err := Write(&buf, []prayer.Times{{}}, Options{TZ: oslo, Now: time.Date(2026, 6, 21, 0, 0, 0, 0, time.UTC)}); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(buf.String(), "X-WR-TIMEZONE:Europe/Oslo\r\n") {
		t.Errorf("missing configured zone:\n%s", buf.String())
	}
}
