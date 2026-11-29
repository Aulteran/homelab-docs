package hijri

import (
	"encoding/json"
	"os"
	"testing"
	"time"
)

type fixtureFile struct {
	Oracle string `json:"oracle"`
	Cases  []struct {
		Gregorian string `json:"gregorian"`
		Hijri     struct {
			Year, Month, Day int
		} `json:"hijri"`
	} `json:"cases"`
}

func TestFixtures(t *testing.T) {
	b, err := os.ReadFile("../../testdata/fixtures/hijri.json")
	if err != nil {
		t.Fatal(err)
	}
	var f fixtureFile
	if err := json.Unmarshal(b, &f); err != nil {
		t.Fatal(err)
	}
	if len(f.Cases) < 400 {
		t.Fatalf("expected at least 400 fixture cases, got %d", len(f.Cases))
	}
	for _, c := range f.Cases {
		g, err := time.Parse("2006-01-02", c.Gregorian)
		if err != nil {
			t.Fatal(err)
		}
		want := Date{c.Hijri.Year, c.Hijri.Month, c.Hijri.Day}
		got := FromGregorian(g.Year(), g.Month(), g.Day(), 0)
		if got != want {
			t.Errorf("%s: got %v, want %v (oracle %s)", c.Gregorian, got, want, f.Oracle)
		}
		y, m, d := ToGregorian(want)
		if y != g.Year() || m != g.Month() || d != g.Day() {
			t.Errorf("ToGregorian(%v) = %d-%02d-%02d, want %s", want, y, m, d, c.Gregorian)
		}
	}
}

func TestKnownDates(t *testing.T) {
	if got := FromGregorian(2024, time.March, 11, 0); got != (Date{1445, 9, 1}) {
		t.Errorf("2024-03-11 = %v, want 1 Ramadan 1445", got)
	}
	if s := (Date{1445, 9, 1}).String(); s != "1 Ramadan 1445 AH" {
		t.Errorf("String = %q", s)
	}
}

func TestRoundTrip(t *testing.T) {
	start := time.Date(1900, 1, 1, 0, 0, 0, 0, time.UTC)
	for i := 0; i < 110000; i += 7 {
		g := start.AddDate(0, 0, i)
		h := FromGregorian(g.Year(), g.Month(), g.Day(), 0)
		if h.Month < 1 || h.Month > 12 || h.Day < 1 || h.Day > 30 {
			t.Fatalf("%s -> invalid %v", g.Format("2006-01-02"), h)
		}
		y, m, d := ToGregorian(h)
		if y != g.Year() || m != g.Month() || d != g.Day() {
			t.Fatalf("%s -> %v -> %d-%02d-%02d", g.Format("2006-01-02"), h, y, m, d)
		}
	}
}

func TestOffset(t *testing.T) {
	base := FromGregorian(2024, time.March, 11, 0)
	if got := FromGregorian(2024, time.March, 11, 1); got != (Date{1445, 9, 2}) {
		t.Errorf("offset +1 = %v (base %v)", got, base)
	}
	if got := FromGregorian(2024, time.March, 11, -1); got != (Date{1445, 8, 30}) && got != (Date{1445, 8, 29}) {
		t.Errorf("offset -1 = %v", got)
	}
	// Offset equals converting the shifted Gregorian day.
	for _, off := range []int{-2, -1, 1, 2} {
		want := FromGregorian(2026, time.March, 20+off, 0)
		if got := FromGregorian(2026, time.March, 20, off); got != want {
			t.Errorf("offset %d: got %v, want %v", off, got, want)
		}
	}
	// Month overflow crosses a month boundary.
	if got, want := FromGregorian(2026, time.January, 31, 1), FromGregorian(2026, time.February, 1, 0); got != want {
		t.Errorf("month crossing: got %v, want %v", got, want)
	}
}

func TestMonthNames(t *testing.T) {
	want := []string{"Muharram", "Safar", "Rabi al-Awwal", "Rabi al-Thani", "Jumada al-Awwal",
		"Jumada al-Thani", "Rajab", "Shaban", "Ramadan", "Shawwal", "Dhu al-Qadah", "Dhu al-Hijjah"}
	for i, w := range want {
		if got := MonthName(i + 1); got != w {
			t.Errorf("MonthName(%d) = %q, want %q", i+1, got, w)
		}
	}
	if MonthName(0) != "" || MonthName(13) != "" {
		t.Error("out-of-range month should be empty")
	}
}
