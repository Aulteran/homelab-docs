package notify

import (
	"context"
	"fmt"
	"log/slog"
	"sort"
	"sync"
	"time"

	"github.com/Aulteran/homelab-docs/waqt/internal/prayer"
	"github.com/Aulteran/homelab-docs/waqt/internal/schedule"
)

const (
	// DefaultGrace is how late a trigger may fire (after a restart or a stall).
	DefaultGrace = 90 * time.Second
	maxSleep     = 30 * time.Second
)

// Clock abstracts time for tests.
type Clock interface {
	Now() time.Time
	NewTimer(d time.Duration) (<-chan time.Time, func() bool)
}

type realClock struct{}

func (realClock) Now() time.Time { return time.Now() }
func (realClock) NewTimer(d time.Duration) (<-chan time.Time, func() bool) {
	t := time.NewTimer(d)
	return t.C, t.Stop
}

// Counters records notification outcomes. *server.Metrics implements it.
type Counters interface {
	IncNotification(channel, result string)
}

// SchedulerOptions configures a Scheduler. Zero values: Grace 90 s, real
// clock, discarded logs, no metrics, in-memory dedupe only (empty StatePath).
type SchedulerOptions struct {
	Prayers   []prayer.Prayer
	Before    []int // minutes before the prayer; 0 = at prayer time
	StatePath string
	Grace     time.Duration
	Clock     Clock
	Logger    *slog.Logger
	Metrics   Counters
	Location  string // display name included in messages
}

// Scheduler fires notifications for the configured prayers.
type Scheduler struct {
	svc  *schedule.Service
	ns   []Notifier
	opts SchedulerOptions
	log  *slog.Logger

	lastFired time.Time
	// firedAtLast holds the keys of triggers already sent whose fireAt equals
	// lastFired. Together with lastFired it dedupes triggers that share an
	// instant (for example sunset and maghrib, or imsak with a 10 minute
	// offset and fajr with none).
	firedAtLast map[string]bool
	warned      map[prayer.Date]bool
}

type trigger struct {
	key    string
	fireAt time.Time
	prayer prayer.Prayer
	time   time.Time // the prayer time
	date   prayer.Date
	before int
}

// NewScheduler returns a Scheduler delivering to every notifier in ns.
func NewScheduler(svc *schedule.Service, ns []Notifier, o SchedulerOptions) *Scheduler {
	if o.Grace <= 0 {
		o.Grace = DefaultGrace
	}
	if o.Clock == nil {
		o.Clock = realClock{}
	}
	log := o.Logger
	if log == nil {
		log = slog.New(slog.DiscardHandler)
	}
	if len(o.Before) == 0 {
		o.Before = []int{0}
	}
	return &Scheduler{svc: svc, ns: ns, opts: o, log: log, warned: map[prayer.Date]bool{}, firedAtLast: map[string]bool{}}
}

// Run blocks until ctx is cancelled, firing notifications as they fall due.
func (s *Scheduler) Run(ctx context.Context) error {
	s.loadState()
	for {
		wait := s.tick(ctx)
		if ctx.Err() != nil {
			return nil
		}
		ch, stop := s.opts.Clock.NewTimer(wait)
		select {
		case <-ctx.Done():
			stop()
			return nil
		case <-ch:
		}
	}
}

func (s *Scheduler) loadState() {
	last, keys, err := loadState(s.opts.StatePath)
	if err != nil {
		s.log.Warn("notification state unusable, starting fresh", "error", err)
		return
	}
	if last.After(s.opts.Clock.Now().Add(time.Minute)) {
		s.log.Warn("notification state is in the future, ignoring it")
		return
	}
	s.lastFired = last
	s.firedAtLast = map[string]bool{}
	for _, k := range keys {
		s.firedAtLast[k] = true
	}
}

// triggers builds the triggers for yesterday, today and tomorrow, sorted by
// fire time. (Yesterday covers an Isha that falls after midnight.)
func (s *Scheduler) triggers(now time.Time) []trigger {
	today := prayer.DateOf(now.In(s.svc.TZ()))
	var out []trigger
	for _, d := range []prayer.Date{today.AddDays(-1), today, today.AddDays(1)} {
		times, err := s.svc.Day(d)
		if err != nil {
			if !s.warned[d] {
				s.warned[d] = true
				s.log.Warn("skipping notifications for date", "date", d.String(), "error", err)
			}
			continue
		}
		for _, p := range s.opts.Prayers {
			pt := prayer.RoundMinute(times.Get(p))
			for _, b := range s.opts.Before {
				out = append(out, trigger{
					key:    fmt.Sprintf("%s/%s/%d", d, p, b),
					fireAt: pt.Add(-time.Duration(b) * time.Minute),
					prayer: p, time: pt, date: d, before: b,
				})
			}
		}
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].fireAt.Before(out[j].fireAt) })
	return out
}

// tick fires everything due now and returns how long to wait before the next
// check: until the next trigger, at most 30 seconds.
func (s *Scheduler) tick(ctx context.Context) time.Duration {
	now := s.opts.Clock.Now()
	trigs := s.triggers(now)
	fired := false
	for _, t := range trigs {
		if t.fireAt.After(now) || s.alreadyFired(t) {
			continue
		}
		if now.Sub(t.fireAt) > s.opts.Grace {
			continue // too old: skip, do not catch up
		}
		if ctx.Err() != nil {
			break
		}
		s.fire(ctx, t)
		if t.fireAt.After(s.lastFired) {
			s.lastFired = t.fireAt
			s.firedAtLast = map[string]bool{}
		}
		s.firedAtLast[t.key] = true
		fired = true
	}
	if fired {
		if err := saveState(s.opts.StatePath, s.lastFired, s.firedKeys()); err != nil {
			s.log.Warn("cannot persist notification state", "error", err)
		}
	}

	now = s.opts.Clock.Now()
	wait := maxSleep
	for _, t := range trigs {
		if t.fireAt.After(now) && !s.alreadyFired(t) {
			if d := t.fireAt.Sub(now); d < wait {
				wait = d
			}
			break
		}
	}
	return wait
}

// alreadyFired reports whether t was sent: it fired before lastFired, or at
// lastFired with its key recorded. A state file from an older version records
// no keys, in which case everything at lastFired counts as sent.
func (s *Scheduler) alreadyFired(t trigger) bool {
	switch {
	case t.fireAt.Before(s.lastFired):
		return true
	case t.fireAt.Equal(s.lastFired):
		return len(s.firedAtLast) == 0 || s.firedAtLast[t.key]
	}
	return false
}

func (s *Scheduler) firedKeys() []string {
	keys := make([]string, 0, len(s.firedAtLast))
	for k := range s.firedAtLast {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	return keys
}

func capitalize(s string) string {
	if s == "" {
		return s
	}
	return string(s[0]-'a'+'A') + s[1:]
}

func (s *Scheduler) message(t trigger) Message {
	name := capitalize(t.prayer.String())
	loc := s.opts.Location
	hij := s.svc.Hijri(t.date).String()
	clock := t.time.In(s.svc.TZ()).Format("15:04")
	m := Message{Prayer: t.prayer, Time: t.time, MinutesBefore: t.before, Location: loc, Hijri: hij}
	if t.before > 0 {
		m.Title = fmt.Sprintf("%s in %d minutes", name, t.before)
		m.Body = fmt.Sprintf("%s at %s", name, clock)
	} else {
		m.Title = fmt.Sprintf("%s time", name)
		m.Body = fmt.Sprintf("It is time for %s (%s)", name, clock)
	}
	if loc != "" {
		m.Body += " - " + loc
	}
	m.Body += " - " + hij
	return m
}

func (s *Scheduler) fire(ctx context.Context, t trigger) {
	msg := s.message(t)
	var wg sync.WaitGroup
	for _, n := range s.ns {
		wg.Add(1)
		go func() {
			defer wg.Done()
			err := n.Send(ctx, msg)
			result := "ok"
			if err != nil {
				result = "error"
				s.log.Warn("notification failed", "channel", n.Name(), "prayer", t.prayer.String(), "error", err)
			} else {
				s.log.Info("notification sent", "channel", n.Name(), "prayer", t.prayer.String(), "minutes_before", t.before)
			}
			if s.opts.Metrics != nil {
				s.opts.Metrics.IncNotification(n.Name(), result)
			}
		}()
	}
	wg.Wait()
}
