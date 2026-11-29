package prayer

import (
	"encoding/json"
	"fmt"
	"math"
	"os"
	"testing"
	"time"
)

type fixtureCase struct {
	City    string            `json:"city"`
	Lat     float64           `json:"lat"`
	Lng     float64           `json:"lng"`
	TZ      string            `json:"tz"`
	Date    string            `json:"date"`
	Method  string            `json:"method"`
	Asr     string            `json:"asr"`
	HighLat string            `json:"high_lat"`
	Times   map[string]string `json:"times"`
}

type fixtureFile struct {
	Oracle string        `json:"oracle"`
	Cases  []fixtureCase `json:"cases"`
}

func parseHighLat(s string) (HighLatRule, bool) {
	for _, r := range []HighLatRule{HighLatNone, HighLatMiddleOfNight, HighLatOneSeventh, HighLatAngleBased} {
		if r.String() == s {
			return r, true
		}
	}
	return 0, false
}

// TestAccuracyAgainstReference compares Compute with adhanpy-generated fixtures
// (testdata/fixtures/prayer_times.json, see scripts/gen_fixtures.py).
func TestAccuracyAgainstReference(t *testing.T) {
	raw, err := os.ReadFile("../../testdata/fixtures/prayer_times.json")
	if err != nil {
		t.Fatal(err)
	}
	var ff fixtureFile
	if err := json.Unmarshal(raw, &ff); err != nil {
		t.Fatal(err)
	}
	if ff.Oracle == "" || len(ff.Cases) < 200 {
		t.Fatalf("fixture file looks wrong: oracle=%q cases=%d", ff.Oracle, len(ff.Cases))
	}
	var maxDev float64
	var worst string
	seen := map[string]bool{}
	for _, c := range ff.Cases {
		seen[c.Method] = true
		seen["hl:"+c.HighLat] = true
		tz := mustTZ(t, c.TZ)
		date, err := ParseDate(c.Date)
		if err != nil {
			t.Fatal(err)
		}
		m, ok := LookupMethod(c.Method)
		hl, ok2 := parseHighLat(c.HighLat)
		if !ok || !ok2 {
			t.Fatalf("fixture uses unknown method %q or high_lat %q", c.Method, c.HighLat)
		}
		asr := AsrStandard
		if c.Asr == "hanafi" {
			asr = AsrHanafi
		}
		got, err := Compute(Location{Latitude: c.Lat, Longitude: c.Lng, TZ: tz}, date,
			Params{Method: m, Asr: asr, HighLat: hl})
		if err != nil {
			t.Errorf("%s %s %s/%s/%s: Compute: %v", c.City, c.Date, c.Method, c.Asr, c.HighLat, err)
			continue
		}
		tol := 1.0
		if math.Abs(c.Lat) > 55 || c.Method == "moonsighting" {
			tol = 2.0
		}
		for _, p := range []Prayer{Fajr, Sunrise, Dhuhr, Asr, Maghrib, Isha} {
			want, err := time.Parse(time.RFC3339, c.Times[p.String()])
			if err != nil {
				t.Fatalf("%s %s %s: bad fixture time for %s: %v", c.City, c.Date, c.Method, p, err)
			}
			have := RoundMinute(got.Get(p))
			dev := math.Abs(have.Sub(want).Minutes())
			if dev > maxDev {
				maxDev = dev
				worst = fmt.Sprintf("%s %s %s %s", c.City, c.Date, c.Method, p)
			}
			if dev > tol {
				t.Errorf("%s %s method=%s asr=%s high_lat=%s %s: expected %s got %s (dev %.0f min, tol %.0f)",
					c.City, c.Date, c.Method, c.Asr, c.HighLat, p,
					want.Format(time.RFC3339), have.In(tz).Format(time.RFC3339), dev, tol)
			}
		}
	}
	for _, k := range []string{"umm_al_qura", "hl:angle_based", "hl:one_seventh", "hl:middle_of_night", "moonsighting", "dubai"} {
		if !seen[k] {
			t.Errorf("fixtures lack coverage for %s", k)
		}
	}
	t.Logf("oracle %s: %d cases, max deviation %.0f min (%s)", ff.Oracle, len(ff.Cases), maxDev, worst)
}

// Tehran and Gulf are not implemented by the oracle, so they get sanity checks.
func TestTehranGulfSanity(t *testing.T) {
	tz := mustTZ(t, "Asia/Riyadh")
	loc := Location{Latitude: 21.4225, Longitude: 39.8262, TZ: tz}
	for _, ds := range []string{"2026-03-20", "2026-06-21", "2026-09-23", "2026-12-21"} {
		d := mustDate(t, ds)
		for _, key := range []string{"tehran", "gulf"} {
			got, err := Compute(loc, d, params(t, key))
			if err != nil {
				t.Fatalf("%s %s: %v", key, ds, err)
			}
			order := []Prayer{Imsak, Fajr, Sunrise, Dhuhr, Asr, Sunset, Maghrib, Isha}
			for i := 1; i < len(order); i++ {
				a, b := got.Get(order[i-1]), got.Get(order[i])
				if !a.Before(b) && !(order[i] == Maghrib && a.Equal(b)) {
					t.Errorf("%s %s: %s (%s) not before %s (%s)", key, ds, order[i-1], a, order[i], b)
				}
			}
			if key == "gulf" {
				if want := got.Maghrib.Add(90 * time.Minute); !got.Isha.Equal(want) {
					t.Errorf("gulf %s: isha %s, want maghrib+90m = %s", ds, got.Isha, want)
				}
			}
			if key == "tehran" {
				if !got.Maghrib.After(got.Sunset) {
					t.Errorf("tehran %s: maghrib %s should be after sunset %s", ds, got.Maghrib, got.Sunset)
				}
				// Jafari midnight (sunset to Fajr) must still follow sunset.
				if got.Midnight.Before(got.Sunset) {
					t.Errorf("tehran %s: midnight %s before sunset", ds, got.Midnight)
				}
			}
		}
	}
}
