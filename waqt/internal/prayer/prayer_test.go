package prayer

import (
	"errors"
	"math"
	"testing"
	"time"
)

func mustTZ(t *testing.T, name string) *time.Location {
	t.Helper()
	tz, err := time.LoadLocation(name)
	if err != nil {
		t.Skipf("tz database unavailable: %v", err)
	}
	return tz
}

func mustDate(t *testing.T, s string) Date {
	t.Helper()
	d, err := ParseDate(s)
	if err != nil {
		t.Fatal(err)
	}
	return d
}

func params(t *testing.T, key string) Params {
	t.Helper()
	m, ok := LookupMethod(key)
	if !ok {
		t.Fatalf("unknown method %q", key)
	}
	return Params{Method: m, HighLat: HighLatMiddleOfNight}
}

func TestParseDate(t *testing.T) {
	good := map[string]Date{
		"2026-02-01": {2026, time.February, 1},
		"2028-02-29": {2028, time.February, 29},
		"1900-01-01": {1900, time.January, 1},
		"2200-12-31": {2200, time.December, 31},
	}
	for in, want := range good {
		got, err := ParseDate(in)
		if err != nil || got != want {
			t.Errorf("ParseDate(%q) = %v, %v; want %v", in, got, err, want)
		}
		if got.String() != in {
			t.Errorf("String round trip %q -> %q", in, got.String())
		}
	}
	for _, in := range []string{"", "2026-2-1", "2026-02-1", "2026-02-30", "2026-13-01", "2026-00-10",
		"2027-02-29", "1800-01-01", "2201-01-01", "2026/02/01", "2026-02-01T00:00", " 2026-02-01", "abcd-ef-gh", "2026-02-0a"} {
		if d, err := ParseDate(in); err == nil {
			t.Errorf("ParseDate(%q) = %v, want error", in, d)
		}
	}
}

func TestDateArithmetic(t *testing.T) {
	d := Date{2026, time.December, 31}
	if got := d.AddDays(1); got != (Date{2027, time.January, 1}) {
		t.Errorf("AddDays(1) = %v", got)
	}
	if got := (Date{2028, time.March, 1}).AddDays(-1); got != (Date{2028, time.February, 29}) {
		t.Errorf("AddDays(-1) = %v", got)
	}
	if got := d.AddDays(0); got != d {
		t.Errorf("AddDays(0) = %v", got)
	}
	loc := time.FixedZone("x", 3*3600)
	if got := DateOf(time.Date(2026, 3, 8, 23, 59, 0, 0, loc)); got != (Date{2026, time.March, 8}) {
		t.Errorf("DateOf = %v", got)
	}
}

func TestPrayerNames(t *testing.T) {
	for p := Imsak; p <= Midnight; p++ {
		got, err := ParsePrayer(p.String())
		if err != nil || got != p {
			t.Errorf("round trip %v: %v, %v", p, got, err)
		}
	}
	if Fajr.String() != "fajr" || Isha.String() != "isha" {
		t.Error("unexpected names")
	}
	if _, err := ParsePrayer("zuhr"); err == nil {
		t.Error("want error for unknown prayer")
	}
	if len(Obligatory) != 5 {
		t.Errorf("Obligatory = %v", Obligatory)
	}
}

func TestMethods(t *testing.T) {
	keys := MethodKeys()
	want := []string{"custom", "dubai", "egypt", "gulf", "isna", "karachi", "moonsighting", "mwl", "tehran", "umm_al_qura"}
	if len(keys) != len(want) {
		t.Fatalf("keys = %v", keys)
	}
	for i := range want {
		if keys[i] != want[i] {
			t.Fatalf("keys = %v, want %v", keys, want)
		}
		if m, ok := LookupMethod(keys[i]); !ok || m.Key != keys[i] || m.Label == "" {
			t.Errorf("LookupMethod(%q) = %+v, %v", keys[i], m, ok)
		}
	}
	if _, ok := LookupMethod("nope"); ok {
		t.Error("unexpected method")
	}
	m, _ := LookupMethod("tehran")
	if m.Midnight != MidnightJafari || m.Maghrib.Degrees != 4.5 {
		t.Errorf("tehran = %+v", m)
	}
	if m, _ := LookupMethod("umm_al_qura"); !m.Isha.IsMinutes || m.Isha.Minutes != 90 {
		t.Errorf("umm_al_qura isha = %+v", m.Isha)
	}
}

func TestRoundMinute(t *testing.T) {
	base := time.Date(2026, 3, 20, 4, 58, 0, 0, time.UTC)
	tests := []struct {
		add  time.Duration
		want time.Duration
	}{
		{0, 0}, {29*time.Second + 999*time.Millisecond, 0}, {30 * time.Second, time.Minute},
		{89 * time.Second, time.Minute}, {90 * time.Second, 2 * time.Minute},
	}
	for _, tc := range tests {
		if got := RoundMinute(base.Add(tc.add)); !got.Equal(base.Add(tc.want)) {
			t.Errorf("RoundMinute(+%v) = %v, want %v", tc.add, got, base.Add(tc.want))
		}
	}
}

type testCity struct {
	name     string
	lat, lng float64
	tz       string
}

var (
	mecca   = testCity{"Mecca", 21.4225, 39.8262, "Asia/Riyadh"}
	london  = testCity{"London", 51.5074, -0.1278, "Europe/London"}
	jakarta = testCity{"Jakarta", -6.2088, 106.8456, "Asia/Jakarta"}
	oslo    = testCity{"Oslo", 59.9139, 10.7522, "Europe/Oslo"}
	chicago = testCity{"Chicago", 41.8781, -87.6298, "America/Chicago"}
)

func (c testCity) loc(t *testing.T) Location {
	return Location{Latitude: c.lat, Longitude: c.lng, TZ: mustTZ(t, c.tz)}
}

func TestOrdering(t *testing.T) {
	dates := []string{"2026-01-15", "2026-02-10", "2026-03-20", "2026-04-15", "2026-05-20", "2026-06-21",
		"2026-07-15", "2026-08-10", "2026-09-23", "2026-10-25", "2026-11-18", "2026-12-21"}
	for _, c := range []testCity{mecca, london, jakarta} {
		loc := c.loc(t)
		for _, key := range []string{"mwl", "umm_al_qura", "tehran", "dubai", "moonsighting"} {
			p := params(t, key)
			for _, ds := range dates {
				tm, err := Compute(loc, mustDate(t, ds), p)
				if err != nil {
					t.Errorf("%s %s %s: %v", c.name, ds, key, err)
					continue
				}
				seq := []struct {
					n string
					v time.Time
				}{{"imsak", tm.Imsak}, {"fajr", tm.Fajr}, {"sunrise", tm.Sunrise}, {"dhuhr", tm.Dhuhr},
					{"asr", tm.Asr}, {"sunset", tm.Sunset}, {"maghrib", tm.Maghrib}, {"isha", tm.Isha}, {"midnight", tm.Midnight}}
				for i := 1; i < len(seq); i++ {
					ok := seq[i-1].v.Before(seq[i].v)
					if seq[i-1].n == "sunset" { // sunset <= maghrib
						ok = !seq[i].v.Before(seq[i-1].v)
					}
					if seq[i-1].n == "isha" && seq[i].n == "midnight" { // isha may follow midnight in summer
						ok = true
					}
					if !ok {
						t.Errorf("%s %s %s: %s (%v) not before %s (%v)", c.name, ds, key,
							seq[i-1].n, seq[i-1].v, seq[i].n, seq[i].v)
					}
				}
				if tm.Date != mustDate(t, ds) {
					t.Errorf("Date = %v", tm.Date)
				}
				if tm.Dhuhr.Location() != loc.TZ {
					t.Errorf("times not in location TZ")
				}
				if tm.Get(Fajr) != tm.Fajr || tm.Get(Midnight) != tm.Midnight || !tm.Get(Prayer(99)).IsZero() {
					t.Error("Get mismatch")
				}
			}
		}
	}
}

func TestMeccaReasonable(t *testing.T) {
	// Mecca, 2026-03-20, Umm al-Qura: sunrise ~06:25, dhuhr ~12:29, maghrib ~18:32 (UTC+3).
	tm, err := Compute(mecca.loc(t), mustDate(t, "2026-03-20"), params(t, "umm_al_qura"))
	if err != nil {
		t.Fatal(err)
	}
	check := func(name string, got time.Time, h, m int) {
		t.Helper()
		want := time.Date(2026, 3, 20, h, m, 0, 0, got.Location())
		if d := got.Sub(want); d < -2*time.Minute || d > 2*time.Minute {
			t.Errorf("%s = %v, want about %02d:%02d", name, got.Format("15:04:05"), h, m)
		}
	}
	check("sunrise", tm.Sunrise, 6, 25)
	check("dhuhr", tm.Dhuhr, 12, 29)
	check("maghrib", tm.Maghrib, 18, 32)
	if d := tm.Isha.Sub(tm.Maghrib); d != 90*time.Minute {
		t.Errorf("isha - maghrib = %v, want 90m", d)
	}
}

func TestHanafiAsrLater(t *testing.T) {
	for _, c := range []testCity{mecca, london, chicago, jakarta} {
		loc := c.loc(t)
		for _, ds := range []string{"2026-03-20", "2026-06-21", "2026-12-21"} {
			p := params(t, "mwl")
			std, err1 := Compute(loc, mustDate(t, ds), p)
			p.Asr = AsrHanafi
			han, err2 := Compute(loc, mustDate(t, ds), p)
			if err1 != nil || err2 != nil {
				t.Fatal(err1, err2)
			}
			if !han.Asr.After(std.Asr) {
				t.Errorf("%s %s: hanafi %v not after standard %v", c.name, ds, han.Asr, std.Asr)
			}
			if !han.Dhuhr.Equal(std.Dhuhr) || !han.Fajr.Equal(std.Fajr) {
				t.Errorf("%s %s: asr school changed other times", c.name, ds)
			}
		}
	}
}

func TestDSTDay(t *testing.T) {
	loc := chicago.loc(t)
	p := params(t, "mwl")
	before, err1 := Compute(loc, mustDate(t, "2026-03-07"), p)
	after, err2 := Compute(loc, mustDate(t, "2026-03-08"), p)
	if err1 != nil || err2 != nil {
		t.Fatal(err1, err2)
	}
	clock := func(x time.Time) float64 { return float64(x.Hour()*60+x.Minute()) + float64(x.Second())/60 }
	for _, pr := range []Prayer{Fajr, Sunrise, Dhuhr, Asr, Maghrib, Isha} {
		diff := clock(after.Get(pr)) - clock(before.Get(pr))
		if math.Abs(diff-60) > 3 {
			t.Errorf("%v: local clock shifted by %.1f min across spring-forward, want about 60", pr, diff)
		}
	}
	_, offBefore := before.Dhuhr.Zone()
	_, offAfter := after.Dhuhr.Zone()
	if offAfter-offBefore != 3600 {
		t.Errorf("zone offsets %d -> %d", offBefore, offAfter)
	}
	// Fall back: clocks shift about -60 min.
	b2, _ := Compute(loc, mustDate(t, "2026-10-31"), p)
	a2, _ := Compute(loc, mustDate(t, "2026-11-01"), p)
	if d := clock(a2.Dhuhr) - clock(b2.Dhuhr); math.Abs(d+60) > 3 {
		t.Errorf("fall back dhuhr shift %.1f, want about -60", d)
	}
}

func TestOsloMidsummer(t *testing.T) {
	loc := oslo.loc(t)
	d := mustDate(t, "2026-06-21")
	for _, rule := range []HighLatRule{HighLatMiddleOfNight, HighLatOneSeventh, HighLatAngleBased} {
		p := params(t, "mwl")
		p.HighLat = rule
		tm, err := Compute(loc, d, p)
		if err != nil {
			t.Fatalf("%v: %v", rule, err)
		}
		if !(tm.Fajr.Before(tm.Sunrise) && tm.Sunrise.Before(tm.Dhuhr) && tm.Dhuhr.Before(tm.Asr) &&
			tm.Asr.Before(tm.Sunset) && tm.Sunset.Before(tm.Isha)) {
			t.Errorf("%v: unordered %+v", rule, tm)
		}
		// Fajr is no earlier (and Isha no later) than the rule's bound.
		night := 0.0
		next, _ := Compute(loc, d.AddDays(1), p)
		night = next.Sunrise.Sub(tm.Sunset).Hours()
		frac := map[HighLatRule]float64{HighLatMiddleOfNight: 0.5, HighLatOneSeventh: 1.0 / 7, HighLatAngleBased: 17.0 / 60}[rule]
		if got := tm.Sunset.Add(time.Duration(frac * night * float64(time.Hour))); tm.Isha.After(got.Add(time.Minute)) {
			t.Errorf("%v: isha %v later than bound %v", rule, tm.Isha, got)
		}
	}
	// Middle of night: twilight never ends at this latitude, so Isha and the next
	// Fajr are both pinned to (about) the middle of the night.
	p := params(t, "mwl")
	tm, _ := Compute(loc, d, p)
	nextDay, _ := Compute(loc, d.AddDays(1), p)
	if gap := nextDay.Fajr.Sub(tm.Isha); gap < -5*time.Minute || gap > 5*time.Minute {
		t.Errorf("isha %v and next fajr %v should coincide at midnight", tm.Isha, nextDay.Fajr)
	}

	// HighLatNone: no bound; the twilight angle is never reached, so Compute fails.
	p.HighLat = HighLatNone
	if _, err := Compute(loc, d, p); !errors.Is(err, ErrNoTwilight) {
		t.Errorf("HighLatNone err = %v, want ErrNoTwilight", err)
	}
	// ...but in winter it works and equals the bounded result.
	w := mustDate(t, "2026-12-21")
	none, err := Compute(loc, w, p)
	if err != nil {
		t.Fatal(err)
	}
	p.HighLat = HighLatMiddleOfNight
	mid, _ := Compute(loc, w, p)
	if !none.Fajr.Equal(mid.Fajr) || !none.Isha.Equal(mid.Isha) {
		t.Errorf("winter: none %v/%v vs bounded %v/%v", none.Fajr, none.Isha, mid.Fajr, mid.Isha)
	}
}

func TestPolar(t *testing.T) {
	loc := Location{Latitude: 78, Longitude: 15.6, TZ: time.UTC} // Svalbard-ish latitude
	for _, ds := range []string{"2026-06-21", "2026-12-21"} {
		if _, err := Compute(loc, mustDate(t, ds), params(t, "mwl")); !errors.Is(err, ErrPolar) {
			t.Errorf("%s: err = %v, want ErrPolar", ds, err)
		}
	}
	if _, err := Compute(loc, mustDate(t, "2026-03-20"), params(t, "mwl")); err != nil {
		t.Errorf("equinox at lat 78 should work: %v", err)
	}
}

func TestMidnightModes(t *testing.T) {
	loc := mecca.loc(t)
	d := mustDate(t, "2026-03-20")
	std, err := Compute(loc, d, Params{Method: mustMethod(t, "mwl"), HighLat: HighLatMiddleOfNight})
	if err != nil {
		t.Fatal(err)
	}
	next, _ := Compute(loc, d.AddDays(1), Params{Method: mustMethod(t, "mwl"), HighLat: HighLatMiddleOfNight})
	want := std.Sunset.Add(next.Sunrise.Sub(std.Sunset) / 2)
	if diff := std.Midnight.Sub(want); diff < -time.Second || diff > time.Second {
		t.Errorf("standard midnight %v, want %v", std.Midnight, want)
	}
	jm := mustMethod(t, "mwl")
	jm.Midnight = MidnightJafari
	jaf, err := Compute(loc, d, Params{Method: jm, HighLat: HighLatMiddleOfNight})
	if err != nil {
		t.Fatal(err)
	}
	if !jaf.Midnight.Before(std.Midnight) {
		t.Errorf("jafari midnight %v should be before standard %v", jaf.Midnight, std.Midnight)
	}
}

func mustMethod(t *testing.T, key string) Method {
	t.Helper()
	m, ok := LookupMethod(key)
	if !ok {
		t.Fatalf("no method %q", key)
	}
	return m
}

func TestTehranMaghribAfterSunset(t *testing.T) {
	tm, err := Compute(mecca.loc(t), mustDate(t, "2026-03-20"), params(t, "tehran"))
	if err != nil {
		t.Fatal(err)
	}
	if d := tm.Maghrib.Sub(tm.Sunset); d < 10*time.Minute || d > 30*time.Minute {
		t.Errorf("tehran maghrib - sunset = %v, want 10..30 min", d)
	}
}

func TestAdjustmentsAndImsak(t *testing.T) {
	loc := mecca.loc(t)
	d := mustDate(t, "2026-03-20")
	base, _ := Compute(loc, d, params(t, "mwl"))
	p := params(t, "mwl")
	p.Adjust = Adjustments{Fajr: -5, Dhuhr: 7, Maghrib: 2, Isha: 3, Imsak: 1, Midnight: -4, Sunrise: 1, Asr: -2}
	adj, _ := Compute(loc, d, p)
	for _, tc := range []struct {
		n         string
		a, b      time.Time
		wantDelta time.Duration
	}{
		{"fajr", adj.Fajr, base.Fajr, -5 * time.Minute},
		{"dhuhr", adj.Dhuhr, base.Dhuhr, 7 * time.Minute},
		{"maghrib", adj.Maghrib, base.Maghrib, 2 * time.Minute},
		{"isha", adj.Isha, base.Isha, 3 * time.Minute},
		{"imsak", adj.Imsak, base.Imsak, 1 * time.Minute},
		{"midnight", adj.Midnight, base.Midnight, -4 * time.Minute},
		{"sunrise", adj.Sunrise, base.Sunrise, time.Minute},
		{"asr", adj.Asr, base.Asr, -2 * time.Minute},
		{"sunset", adj.Sunset, base.Sunset, 0},
	} {
		if d := tc.a.Sub(tc.b) - tc.wantDelta; d < -time.Millisecond || d > time.Millisecond {
			t.Errorf("%s delta = %v, want %v", tc.n, tc.a.Sub(tc.b), tc.wantDelta)
		}
	}
	// Default Imsak is 10 minutes before the (unadjusted) Fajr; method adjust stacks with user adjust.
	if d := base.Fajr.Sub(base.Imsak); d != 10*time.Minute {
		t.Errorf("imsak gap = %v", d)
	}
	dub, _ := Compute(loc, d, params(t, "dubai"))
	mwl := base
	if d := dub.Dhuhr.Sub(mwl.Dhuhr); d != 2*time.Minute { // dubai +3 vs mwl +1
		t.Errorf("dubai vs mwl dhuhr = %v, want 2m", d)
	}
}

func TestElevation(t *testing.T) {
	loc := mecca.loc(t)
	d := mustDate(t, "2026-03-20")
	p := params(t, "mwl")
	sea, _ := Compute(loc, d, p)
	loc.Elevation = 2000
	high, _ := Compute(loc, d, p)
	if !high.Sunrise.Before(sea.Sunrise) || !high.Sunset.After(sea.Sunset) {
		t.Errorf("elevation should widen the day: sunrise %v vs %v, sunset %v vs %v", high.Sunrise, sea.Sunrise, high.Sunset, sea.Sunset)
	}
	if !high.Dhuhr.Equal(sea.Dhuhr) {
		t.Error("elevation must not move dhuhr")
	}
}

func TestMoonsighting(t *testing.T) {
	for _, c := range []testCity{mecca, london, oslo, chicago} {
		loc := c.loc(t)
		for _, ds := range []string{"2026-03-20", "2026-06-21", "2026-12-21"} {
			tm, err := Compute(loc, mustDate(t, ds), params(t, "moonsighting"))
			if err != nil {
				t.Errorf("%s %s: %v", c.name, ds, err)
				continue
			}
			if !tm.Fajr.Before(tm.Sunrise) || !tm.Sunset.Before(tm.Isha) {
				t.Errorf("%s %s: unordered fajr/sunrise/sunset/isha", c.name, ds)
			}
		}
	}
	// Seasonal formula spot checks (latitude 0 is 75 minutes everywhere).
	if got := seasonMorningMinutes(0, 100, 2026); math.Abs(got-(75+(75-75)/91.0*0)) > 1e-9 {
		t.Errorf("morning at equator = %v, want 75", got)
	}
	if got := seasonEveningMinutes(0, 200, 2026); math.Abs(got-75) > 1e-9 {
		t.Errorf("evening at equator = %v, want 75", got)
	}
	// Winter-solstice anchor at latitude 55: a = 75 + 28.65.
	if got := seasonMorningMinutes(55, 355, 2026); math.Abs(got-103.65) > 0.05 {
		t.Errorf("morning at day-of-solstice = %v, want ~103.65", got)
	}
	if daysSinceSolstice(356, 2026, 40) != 1 || daysSinceSolstice(1, 2026, 40) != 11 {
		t.Error("northern daysSinceSolstice")
	}
	if daysSinceSolstice(172, 2026, -30) != 0 || daysSinceSolstice(173, 2028, -30) != 0 || daysSinceSolstice(10, 2026, -30) != 203 {
		t.Error("southern daysSinceSolstice")
	}
}

func TestComputeValidation(t *testing.T) {
	d := mustDate(t, "2026-03-20")
	p := params(t, "mwl")
	if _, err := Compute(Location{Latitude: 91, TZ: time.UTC}, d, p); err == nil {
		t.Error("want latitude error")
	}
	if _, err := Compute(Location{Longitude: 181, TZ: time.UTC}, d, p); err == nil {
		t.Error("want longitude error")
	}
	if _, err := Compute(Location{}, d, p); err == nil {
		t.Error("want tz error")
	}
	if _, err := Compute(Location{TZ: time.UTC}, d, params(t, "custom")); err == nil {
		t.Error("custom without angles must error")
	}
}

func TestSouthernAndDateLineLongitudes(t *testing.T) {
	// Auckland (UTC+13 in summer) and Honolulu (UTC-10): times must land on the requested civil date.
	for _, c := range []testCity{{"Auckland", -36.85, 174.76, "Pacific/Auckland"}, {"Honolulu", 21.3, -157.86, "Pacific/Honolulu"}} {
		loc := c.loc(t)
		d := mustDate(t, "2026-01-10")
		tm, err := Compute(loc, d, params(t, "mwl"))
		if err != nil {
			t.Fatal(err)
		}
		for _, pr := range []Prayer{Fajr, Sunrise, Dhuhr, Asr, Maghrib} {
			if DateOf(tm.Get(pr)) != d {
				t.Errorf("%s %v on %v, want %v", c.name, pr, DateOf(tm.Get(pr)), d)
			}
		}
		if h := tm.Dhuhr.Hour(); h < 12 || h > 13 {
			t.Errorf("%s dhuhr hour %d", c.name, h)
		}
	}
}
