package schedule

import (
	"errors"
	"sync"
	"testing"
	"time"

	"github.com/Aulteran/homelab-docs/waqt/internal/prayer"
)

func mustTZ(t *testing.T, name string) *time.Location {
	t.Helper()
	l, err := time.LoadLocation(name)
	if err != nil {
		t.Fatal(err)
	}
	return l
}

func mecca(t *testing.T) *Service {
	m, _ := prayer.LookupMethod("umm_al_qura")
	return New(prayer.Location{Latitude: 21.4225, Longitude: 39.8262, TZ: mustTZ(t, "Asia/Riyadh")},
		prayer.Params{Method: m}, 0)
}

func chicago(t *testing.T) *Service {
	m, _ := prayer.LookupMethod("isna")
	return New(prayer.Location{Latitude: 41.8781, Longitude: -87.6298, TZ: mustTZ(t, "America/Chicago")},
		prayer.Params{Method: m}, 0)
}

func day(t *testing.T, s *Service, d prayer.Date) prayer.Times {
	t.Helper()
	tm, err := s.Day(d)
	if err != nil {
		t.Fatal(err)
	}
	return tm
}

func TestNextPrevious(t *testing.T) {
	s := mecca(t)
	d := prayer.Date{Year: 2026, Month: 3, Day: 20}
	tm := day(t, s, d)
	r := prayer.RoundMinute
	tomorrow := day(t, s, d.AddDays(1))
	yesterday := day(t, s, d.AddDays(-1))

	tests := []struct {
		name     string
		now      time.Time
		wantNext prayer.Prayer
		nextAt   time.Time
		wantPrev prayer.Prayer
		prevAt   time.Time
	}{
		{"before fajr", tm.Fajr.Add(-time.Hour), prayer.Fajr, r(tm.Fajr), prayer.Isha, r(yesterday.Isha)},
		{"between dhuhr and asr", tm.Dhuhr.Add(time.Minute), prayer.Asr, r(tm.Asr), prayer.Dhuhr, r(tm.Dhuhr)},
		{"exactly at asr", r(tm.Asr), prayer.Maghrib, r(tm.Maghrib), prayer.Asr, r(tm.Asr)},
		{"after isha", tm.Isha.Add(time.Minute), prayer.Fajr, r(tomorrow.Fajr), prayer.Isha, r(tm.Isha)},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			n, err := s.Next(tc.now, prayer.Obligatory)
			if err != nil {
				t.Fatal(err)
			}
			if n.Prayer != tc.wantNext || !n.Time.Equal(tc.nextAt) {
				t.Errorf("Next = %v @ %v, want %v @ %v", n.Prayer, n.Time, tc.wantNext, tc.nextAt)
			}
			p, err := s.Previous(tc.now, prayer.Obligatory)
			if err != nil {
				t.Fatal(err)
			}
			if p.Prayer != tc.wantPrev || !p.Time.Equal(tc.prevAt) {
				t.Errorf("Previous = %v @ %v, want %v @ %v", p.Prayer, p.Time, tc.wantPrev, tc.prevAt)
			}
		})
	}
}

func TestNextAfterIshaIsTomorrowFajrDate(t *testing.T) {
	s := mecca(t)
	d := prayer.Date{Year: 2026, Month: 3, Day: 20}
	n, err := s.Next(day(t, s, d).Isha.Add(time.Minute), prayer.Obligatory)
	if err != nil {
		t.Fatal(err)
	}
	if n.Prayer != prayer.Fajr || n.Date != d.AddDays(1) {
		t.Errorf("got %v on %v", n.Prayer, n.Date)
	}
}

func TestEmptySet(t *testing.T) {
	s := mecca(t)
	if _, err := s.Next(time.Now(), nil); !errors.Is(err, ErrNoEvent) {
		t.Errorf("Next err = %v", err)
	}
	if _, err := s.Previous(time.Now(), nil); !errors.Is(err, ErrNoEvent) {
		t.Errorf("Previous err = %v", err)
	}
}

func TestSubsetFilter(t *testing.T) {
	s := mecca(t)
	tm := day(t, s, prayer.Date{Year: 2026, Month: 3, Day: 20})
	n, err := s.Next(tm.Fajr.Add(-time.Hour), []prayer.Prayer{prayer.Sunrise})
	if err != nil || n.Prayer != prayer.Sunrise {
		t.Errorf("got %v, %v", n, err)
	}
}

func TestDSTSpringForward(t *testing.T) {
	s := chicago(t)
	// 2026-03-08 is the US spring-forward day; the night before has 23 hours.
	d := prayer.Date{Year: 2026, Month: 3, Day: 8}
	tm := day(t, s, d)
	prevDay := day(t, s, d.AddDays(-1))

	// Between Isha on the 7th and Fajr on the 8th (clock jumps 02:00 -> 03:00).
	now := prevDay.Isha.Add(time.Hour)
	n, err := s.Next(now, prayer.Obligatory)
	if err != nil {
		t.Fatal(err)
	}
	if n.Prayer != prayer.Fajr || n.Date != d || !n.Time.Equal(prayer.RoundMinute(tm.Fajr)) {
		t.Errorf("Next = %v on %v @ %v", n.Prayer, n.Date, n.Time)
	}
	p, err := s.Previous(now, prayer.Obligatory)
	if err != nil || p.Prayer != prayer.Isha || p.Date != d.AddDays(-1) {
		t.Errorf("Previous = %+v, %v", p, err)
	}
	// Dhuhr's wall clock moves by about one hour.
	h7 := prevDay.Dhuhr.Hour()
	h8 := tm.Dhuhr.Hour()
	if h8-h7 != 1 {
		t.Errorf("Dhuhr clock hour %d -> %d, want +1", h7, h8)
	}
	if _, off := tm.Fajr.Zone(); off != -5*3600 {
		t.Errorf("Fajr offset %d, want CDT (-5h)", off)
	}
}

func TestTodayUsesServiceZone(t *testing.T) {
	s := mecca(t)
	// 2026-03-19 22:30 UTC is already 2026-03-20 in Riyadh (UTC+3).
	tm, err := s.Today(time.Date(2026, 3, 19, 22, 30, 0, 0, time.UTC))
	if err != nil {
		t.Fatal(err)
	}
	if want := (prayer.Date{Year: 2026, Month: 3, Day: 20}); tm.Date != want {
		t.Errorf("Today date = %v, want %v", tm.Date, want)
	}
}

func TestRange(t *testing.T) {
	s := mecca(t)
	from := prayer.Date{Year: 2026, Month: 2, Day: 27}
	days, err := s.Range(from, 4)
	if err != nil || len(days) != 4 {
		t.Fatalf("len=%d err=%v", len(days), err)
	}
	if days[3].Date != (prayer.Date{Year: 2026, Month: 3, Day: 2}) {
		t.Errorf("last date %v", days[3].Date)
	}
	for _, n := range []int{0, -1, MaxCacheDays + 1} {
		if _, err := s.Range(from, n); err == nil {
			t.Errorf("Range(%d) should fail", n)
		}
	}
}

func TestPolarSkipsDay(t *testing.T) {
	m, _ := prayer.LookupMethod("mwl")
	s := New(prayer.Location{Latitude: 78, Longitude: 15, TZ: time.UTC}, prayer.Params{Method: m}, 0)
	if _, err := s.Day(prayer.Date{Year: 2026, Month: 6, Day: 21}); !errors.Is(err, prayer.ErrPolar) {
		t.Fatalf("err = %v", err)
	}
	if _, err := s.Next(time.Date(2026, 6, 21, 12, 0, 0, 0, time.UTC), prayer.Obligatory); !errors.Is(err, prayer.ErrPolar) {
		t.Errorf("Next err = %v, want ErrPolar", err)
	}
}

func TestHijriOffset(t *testing.T) {
	m, _ := prayer.LookupMethod("mwl")
	loc := prayer.Location{Latitude: 21.4225, Longitude: 39.8262, TZ: time.UTC}
	d := prayer.Date{Year: 2024, Month: 3, Day: 11} // 1 Ramadan 1445
	if h := New(loc, prayer.Params{Method: m}, 0).Hijri(d); h.Month != 9 || h.Day != 1 || h.Year != 1445 {
		t.Errorf("offset 0: %v", h)
	}
	if h := New(loc, prayer.Params{Method: m}, 1).Hijri(d); h.Day != 2 {
		t.Errorf("offset 1: %v", h)
	}
}

func TestCacheBounded(t *testing.T) {
	s := mecca(t)
	from := prayer.Date{Year: 2026, Month: 1, Day: 1}
	for i := 0; i < MaxCacheDays+40; i++ {
		day(t, s, from.AddDays(i))
	}
	s.mu.Lock()
	n := len(s.cache)
	s.mu.Unlock()
	if n > MaxCacheDays {
		t.Errorf("cache size %d exceeds %d", n, MaxCacheDays)
	}
}

func TestConcurrentDay(t *testing.T) {
	s := mecca(t)
	base := prayer.Date{Year: 2026, Month: 3, Day: 1}
	var wg sync.WaitGroup
	for g := 0; g < 16; g++ {
		wg.Add(1)
		go func(g int) {
			defer wg.Done()
			for i := 0; i < 60; i++ {
				d := base.AddDays((i + g) % 30)
				if _, err := s.Day(d); err != nil {
					t.Error(err)
					return
				}
				if _, err := s.Next(time.Date(2026, 3, 10, 12, 0, 0, 0, time.UTC), prayer.Obligatory); err != nil {
					t.Error(err)
					return
				}
			}
		}(g)
	}
	wg.Wait()
}
