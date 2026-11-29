// Package schedule wraps the prayer engine with a bounded cache and the
// "next" and "previous" prayer lookups used by the server and the notifier.
package schedule

import (
	"errors"
	"fmt"
	"sort"
	"sync"
	"time"

	"github.com/Aulteran/homelab-docs/waqt/internal/hijri"
	"github.com/Aulteran/homelab-docs/waqt/internal/prayer"
)

// MaxCacheDays bounds the number of cached days (and the length of a Range).
const MaxCacheDays = 512

// ErrNoEvent is returned by Next and Previous when no matching prayer exists
// in the searched window (for example an empty prayer set).
var ErrNoEvent = errors.New("no matching prayer in the searched window")

// Event is one prayer occurrence. Time is rounded to the minute; Date is the
// calendar day the prayer belongs to (Isha may fall on the following day).
type Event struct {
	Prayer prayer.Prayer
	Time   time.Time
	Date   prayer.Date
}

// Service computes and caches prayer times for one location and parameter
// set. It is safe for concurrent use.
type Service struct {
	loc         prayer.Location
	params      prayer.Params
	hijriOffset int

	mu    sync.Mutex
	cache map[prayer.Date]prayer.Times
}

// New returns a Service. loc.TZ must be non-nil.
func New(loc prayer.Location, p prayer.Params, hijriOffset int) *Service {
	if loc.TZ == nil {
		loc.TZ = time.UTC
	}
	return &Service{loc: loc, params: p, hijriOffset: hijriOffset, cache: make(map[prayer.Date]prayer.Times)}
}

// TZ returns the location's time zone.
func (s *Service) TZ() *time.Location { return s.loc.TZ }

// Hijri returns the Hijri date for the Gregorian date d, honouring the offset.
func (s *Service) Hijri(d prayer.Date) hijri.Date {
	return hijri.FromGregorian(d.Year, d.Month, d.Day, s.hijriOffset)
}

// Day returns the (full precision) times for d. Errors such as
// prayer.ErrPolar are not cached.
func (s *Service) Day(d prayer.Date) (prayer.Times, error) {
	s.mu.Lock()
	if t, ok := s.cache[d]; ok {
		s.mu.Unlock()
		return t, nil
	}
	s.mu.Unlock()

	t, err := prayer.Compute(s.loc, d, s.params)
	if err != nil {
		return prayer.Times{}, err
	}

	s.mu.Lock()
	if len(s.cache) >= MaxCacheDays {
		clear(s.cache)
	}
	s.cache[d] = t
	s.mu.Unlock()
	return t, nil
}

// Range returns the times for days consecutive dates starting at from.
func (s *Service) Range(from prayer.Date, days int) ([]prayer.Times, error) {
	if days < 1 || days > MaxCacheDays {
		return nil, fmt.Errorf("days must be between 1 and %d (got %d)", MaxCacheDays, days)
	}
	out := make([]prayer.Times, 0, days)
	for i := 0; i < days; i++ {
		d := from.AddDays(i)
		t, err := s.Day(d)
		if err != nil {
			return nil, fmt.Errorf("%s: %w", d, err)
		}
		out = append(out, t)
	}
	return out, nil
}

// Today returns the times for the date of now in the service's time zone.
func (s *Service) Today(now time.Time) (prayer.Times, error) {
	return s.Day(prayer.DateOf(now.In(s.loc.TZ)))
}

// events lists the events of set for D-1..D+2 (D = now's date), sorted by
// time. Days that cannot be computed (polar) are skipped; if nothing at all
// could be computed the last error is returned.
func (s *Service) events(now time.Time, set []prayer.Prayer) ([]Event, error) {
	if len(set) == 0 {
		return nil, ErrNoEvent
	}
	today := prayer.DateOf(now.In(s.loc.TZ))
	var evs []Event
	var lastErr error
	ok := 0
	for off := -1; off <= 2; off++ {
		d := today.AddDays(off)
		t, err := s.Day(d)
		if err != nil {
			lastErr = fmt.Errorf("%s: %w", d, err)
			continue
		}
		ok++
		for _, p := range set {
			evs = append(evs, Event{Prayer: p, Time: prayer.RoundMinute(t.Get(p)), Date: d})
		}
	}
	if ok == 0 {
		return nil, lastErr
	}
	sort.SliceStable(evs, func(i, j int) bool { return evs[i].Time.Before(evs[j].Time) })
	return evs, nil
}

// Next returns the first event in set strictly after now.
func (s *Service) Next(now time.Time, set []prayer.Prayer) (Event, error) {
	evs, err := s.events(now, set)
	if err != nil {
		return Event{}, err
	}
	for _, e := range evs {
		if e.Time.After(now) {
			return e, nil
		}
	}
	return Event{}, ErrNoEvent
}

// Previous returns the last event in set at or before now.
func (s *Service) Previous(now time.Time, set []prayer.Prayer) (Event, error) {
	evs, err := s.events(now, set)
	if err != nil {
		return Event{}, err
	}
	for i := len(evs) - 1; i >= 0; i-- {
		if !evs[i].Time.After(now) {
			return evs[i], nil
		}
	}
	return Event{}, ErrNoEvent
}
