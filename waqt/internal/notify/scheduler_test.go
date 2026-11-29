package notify

import (
	"bytes"
	"context"
	"errors"
	"log/slog"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/Aulteran/homelab-docs/waqt/internal/prayer"
	"github.com/Aulteran/homelab-docs/waqt/internal/schedule"
)

type fakeClock struct {
	mu     sync.Mutex
	now    time.Time
	timers []*fakeTimer
}

type fakeTimer struct {
	at      time.Time
	ch      chan time.Time
	stopped bool
}

func (c *fakeClock) Now() time.Time {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.now
}

func (c *fakeClock) NewTimer(d time.Duration) (<-chan time.Time, func() bool) {
	c.mu.Lock()
	defer c.mu.Unlock()
	t := &fakeTimer{at: c.now.Add(d), ch: make(chan time.Time, 1)}
	c.timers = append(c.timers, t)
	return t.ch, func() bool { c.mu.Lock(); defer c.mu.Unlock(); was := !t.stopped; t.stopped = true; return was }
}

func (c *fakeClock) Advance(d time.Duration) {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.now = c.now.Add(d)
	for _, t := range c.timers {
		if !t.stopped && !t.at.After(c.now) {
			t.stopped = true
			t.ch <- c.now
		}
	}
}

func (c *fakeClock) pending() int {
	c.mu.Lock()
	defer c.mu.Unlock()
	n := 0
	for _, t := range c.timers {
		if !t.stopped {
			n++
		}
	}
	return n
}

type recorder struct {
	name string
	mu   sync.Mutex
	msgs []Message
	err  error
}

func (r *recorder) Name() string { return r.name }
func (r *recorder) Send(_ context.Context, m Message) error {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.msgs = append(r.msgs, m)
	return r.err
}
func (r *recorder) got() []Message {
	r.mu.Lock()
	defer r.mu.Unlock()
	return append([]Message(nil), r.msgs...)
}

type countRec struct {
	mu sync.Mutex
	m  map[string]int
}

func (c *countRec) IncNotification(ch, res string) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.m == nil {
		c.m = map[string]int{}
	}
	c.m[ch+"/"+res]++
}

func newSvc(t *testing.T, tz string, lat, lng float64) *schedule.Service {
	t.Helper()
	loc, err := time.LoadLocation(tz)
	if err != nil {
		t.Fatal(err)
	}
	m, _ := prayer.LookupMethod("mwl")
	return schedule.New(prayer.Location{Latitude: lat, Longitude: lng, TZ: loc}, prayer.Params{Method: m}, 0)
}

func meccaSvc(t *testing.T) *schedule.Service { return newSvc(t, "Asia/Riyadh", 21.4225, 39.8262) }

func ptime(t *testing.T, svc *schedule.Service, d prayer.Date, p prayer.Prayer) time.Time {
	t.Helper()
	tt, err := svc.Day(d)
	if err != nil {
		t.Fatal(err)
	}
	return prayer.RoundMinute(tt.Get(p))
}

// drive ticks the scheduler, advancing the clock by each returned wait, until
// the clock reaches end.
func drive(s *Scheduler, c *fakeClock, end time.Time) {
	for c.Now().Before(end) {
		w := s.tick(context.Background())
		c.Advance(w)
	}
}

var day = prayer.Date{Year: 2026, Month: 3, Day: 20}

func TestNormalDayFiresFiveInOrder(t *testing.T) {
	svc := meccaSvc(t)
	start := time.Date(2026, 3, 20, 0, 0, 0, 0, svc.TZ())
	clock := &fakeClock{now: start}
	rec := &recorder{name: "rec"}
	cnt := &countRec{}
	s := NewScheduler(svc, []Notifier{rec}, SchedulerOptions{
		Prayers: prayer.Obligatory, Before: []int{0}, Clock: clock, Metrics: cnt, Location: "Mecca",
	})
	drive(s, clock, start.Add(24*time.Hour))
	got := rec.got()
	if len(got) != 5 {
		t.Fatalf("want 5 notifications, got %d: %+v", len(got), got)
	}
	for i, p := range prayer.Obligatory {
		if got[i].Prayer != p {
			t.Fatalf("#%d: %v want %v", i, got[i].Prayer, p)
		}
		if !got[i].Time.Equal(ptime(t, svc, day, p)) {
			t.Fatalf("#%d time %v", i, got[i].Time)
		}
		if got[i].Location != "Mecca" || got[i].Hijri == "" || got[i].MinutesBefore != 0 {
			t.Fatalf("#%d meta %+v", i, got[i])
		}
	}
	if got[0].Title != "Fajr time" || !strings.Contains(got[0].Body, "Mecca") {
		t.Fatalf("message %+v", got[0])
	}
	if cnt.m["rec/ok"] != 5 {
		t.Fatalf("metrics %v", cnt.m)
	}
}

func TestFiresAtExactTime(t *testing.T) {
	svc := meccaSvc(t)
	dh := ptime(t, svc, day, prayer.Dhuhr)
	clock := &fakeClock{now: dh.Add(-20 * time.Second)}
	rec := &recorder{name: "rec"}
	s := NewScheduler(svc, []Notifier{rec}, SchedulerOptions{Prayers: []prayer.Prayer{prayer.Dhuhr}, Clock: clock})
	w := s.tick(context.Background())
	if w != 20*time.Second || len(rec.got()) != 0 {
		t.Fatalf("wait %v got %d", w, len(rec.got()))
	}
	clock.Advance(w)
	s.tick(context.Background())
	if len(rec.got()) != 1 {
		t.Fatalf("want 1, got %d", len(rec.got()))
	}
}

func TestSleepCappedAt30s(t *testing.T) {
	svc := meccaSvc(t)
	dh := ptime(t, svc, day, prayer.Dhuhr)
	clock := &fakeClock{now: dh.Add(-3 * time.Hour)}
	s := NewScheduler(svc, []Notifier{&recorder{}}, SchedulerOptions{Prayers: []prayer.Prayer{prayer.Dhuhr}, Clock: clock})
	if w := s.tick(context.Background()); w != 30*time.Second {
		t.Fatalf("wait %v", w)
	}
}

func TestRestartAfterFireWithStateNoDuplicate(t *testing.T) {
	svc := meccaSvc(t)
	state := filepath.Join(t.TempDir(), "state.json")
	dh := ptime(t, svc, day, prayer.Dhuhr)
	opts := func(c Clock) SchedulerOptions {
		return SchedulerOptions{Prayers: []prayer.Prayer{prayer.Dhuhr}, StatePath: state, Clock: c}
	}

	c1 := &fakeClock{now: dh}
	r1 := &recorder{name: "a"}
	s1 := NewScheduler(svc, []Notifier{r1}, opts(c1))
	s1.loadState()
	s1.tick(context.Background())
	if len(r1.got()) != 1 {
		t.Fatal("first run should fire")
	}
	if _, err := os.Stat(state); err != nil {
		t.Fatalf("state not persisted: %v", err)
	}

	// Restart 20 s later (inside grace) with the persisted state.
	c2 := &fakeClock{now: dh.Add(20 * time.Second)}
	r2 := &recorder{name: "a"}
	s2 := NewScheduler(svc, []Notifier{r2}, opts(c2))
	s2.loadState()
	s2.tick(context.Background())
	if len(r2.got()) != 0 {
		t.Fatalf("duplicate after restart: %v", r2.got())
	}
}

func TestRestartWithoutStateWithinGraceFiresOnce(t *testing.T) {
	svc := meccaSvc(t)
	dh := ptime(t, svc, day, prayer.Dhuhr)
	clock := &fakeClock{now: dh.Add(60 * time.Second)}
	rec := &recorder{name: "a"}
	s := NewScheduler(svc, []Notifier{rec}, SchedulerOptions{Prayers: []prayer.Prayer{prayer.Dhuhr}, Clock: clock})
	s.loadState()
	s.tick(context.Background())
	s.tick(context.Background())
	if len(rec.got()) != 1 {
		t.Fatalf("want exactly 1, got %d", len(rec.got()))
	}
}

func TestMissedBeyondGraceIsSkipped(t *testing.T) {
	svc := meccaSvc(t)
	dh := ptime(t, svc, day, prayer.Dhuhr)
	clock := &fakeClock{now: dh.Add(120 * time.Second)}
	rec := &recorder{name: "a"}
	s := NewScheduler(svc, []Notifier{rec}, SchedulerOptions{Prayers: []prayer.Prayer{prayer.Dhuhr}, Clock: clock})
	s.tick(context.Background())
	if len(rec.got()) != 0 {
		t.Fatal("stale trigger fired")
	}
}

func TestStateNotWrittenUnlessFired(t *testing.T) {
	svc := meccaSvc(t)
	state := filepath.Join(t.TempDir(), "state.json")
	dh := ptime(t, svc, day, prayer.Dhuhr)
	clock := &fakeClock{now: dh.Add(-time.Hour)}
	s := NewScheduler(svc, []Notifier{&recorder{}}, SchedulerOptions{Prayers: []prayer.Prayer{prayer.Dhuhr}, StatePath: state, Clock: clock})
	s.tick(context.Background())
	if _, err := os.Stat(state); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("state written without a fire")
	}
}

func TestCorruptAndFutureStateStartFresh(t *testing.T) {
	svc := meccaSvc(t)
	dh := ptime(t, svc, day, prayer.Dhuhr)
	state := filepath.Join(t.TempDir(), "state.json")

	_ = os.WriteFile(state, []byte("###"), 0o600)
	var logs bytes.Buffer
	log := slog.New(slog.NewTextHandler(&logs, nil))
	rec := &recorder{}
	s := NewScheduler(svc, []Notifier{rec}, SchedulerOptions{Prayers: []prayer.Prayer{prayer.Dhuhr}, StatePath: state, Clock: &fakeClock{now: dh}, Logger: log})
	s.loadState()
	s.tick(context.Background())
	if len(rec.got()) != 1 || !strings.Contains(logs.String(), "starting fresh") {
		t.Fatalf("corrupt state: fired=%d logs=%s", len(rec.got()), logs.String())
	}

	// A last-fired time in the future (clock moved back) must not suppress.
	if err := saveState(state, dh.Add(48*time.Hour), nil); err != nil {
		t.Fatal(err)
	}
	rec2 := &recorder{}
	s2 := NewScheduler(svc, []Notifier{rec2}, SchedulerOptions{Prayers: []prayer.Prayer{prayer.Dhuhr}, StatePath: state, Clock: &fakeClock{now: dh}})
	s2.loadState()
	s2.tick(context.Background())
	if len(rec2.got()) != 1 {
		t.Fatal("future state suppressed notifications")
	}
}

func TestDSTDayFiresEachPrayerOnce(t *testing.T) {
	svc := newSvc(t, "America/Chicago", 41.8781, -87.6298)
	d := prayer.Date{Year: 2026, Month: 3, Day: 8} // spring forward
	start := time.Date(2026, 3, 8, 0, 0, 0, 0, svc.TZ())
	end := time.Date(2026, 3, 9, 0, 0, 0, 0, svc.TZ())
	if end.Sub(start) != 23*time.Hour {
		t.Fatalf("test premise: day is %v", end.Sub(start))
	}
	clock := &fakeClock{now: start}
	rec := &recorder{name: "rec"}
	s := NewScheduler(svc, []Notifier{rec}, SchedulerOptions{Prayers: prayer.Obligatory, Clock: clock})
	drive(s, clock, end)
	got := rec.got()
	if len(got) != 5 {
		t.Fatalf("want 5, got %d", len(got))
	}
	for i, p := range prayer.Obligatory {
		if got[i].Prayer != p || !got[i].Time.Equal(ptime(t, svc, d, p)) {
			t.Fatalf("#%d %v at %v", i, got[i].Prayer, got[i].Time)
		}
	}
}

func TestBeforeOffsets(t *testing.T) {
	svc := meccaSvc(t)
	dh := ptime(t, svc, day, prayer.Dhuhr)
	clock := &fakeClock{now: dh.Add(-time.Hour)}
	rec := &recorder{name: "rec"}
	s := NewScheduler(svc, []Notifier{rec}, SchedulerOptions{
		Prayers: []prayer.Prayer{prayer.Dhuhr}, Before: []int{30, 10, 0}, Clock: clock,
	})
	drive(s, clock, dh.Add(time.Minute))
	got := rec.got()
	if len(got) != 3 {
		t.Fatalf("want 3, got %d", len(got))
	}
	for i, want := range []int{30, 10, 0} {
		if got[i].MinutesBefore != want {
			t.Fatalf("#%d before=%d want %d", i, got[i].MinutesBefore, want)
		}
		if !got[i].Time.Equal(dh) {
			t.Fatalf("#%d Time should be the prayer time", i)
		}
	}
	if got[0].Title != "Dhuhr in 30 minutes" || got[2].Title != "Dhuhr time" {
		t.Fatalf("titles %q %q", got[0].Title, got[2].Title)
	}
}

func TestFailedSendCountedAndStillMarkedFired(t *testing.T) {
	svc := meccaSvc(t)
	dh := ptime(t, svc, day, prayer.Dhuhr)
	clock := &fakeClock{now: dh}
	bad := &recorder{name: "bad", err: errors.New("boom")}
	good := &recorder{name: "good"}
	cnt := &countRec{}
	s := NewScheduler(svc, []Notifier{bad, good}, SchedulerOptions{Prayers: []prayer.Prayer{prayer.Dhuhr}, Clock: clock, Metrics: cnt})
	s.tick(context.Background())
	s.tick(context.Background())
	if len(bad.got()) != 1 || len(good.got()) != 1 {
		t.Fatalf("each channel exactly once: %d %d", len(bad.got()), len(good.got()))
	}
	if cnt.m["bad/error"] != 1 || cnt.m["good/ok"] != 1 {
		t.Fatalf("metrics %v", cnt.m)
	}
}

func TestPolarDayIsSkippedWithWarning(t *testing.T) {
	svc := newSvc(t, "Arctic/Longyearbyen", 78.2, 15.6)
	var logs bytes.Buffer
	log := slog.New(slog.NewTextHandler(&logs, nil))
	clock := &fakeClock{now: time.Date(2026, 6, 21, 12, 0, 0, 0, svc.TZ())}
	rec := &recorder{}
	s := NewScheduler(svc, []Notifier{rec}, SchedulerOptions{Prayers: prayer.Obligatory, Clock: clock, Logger: log})
	if w := s.tick(context.Background()); w != maxSleep {
		t.Fatalf("wait %v", w)
	}
	if len(rec.got()) != 0 || !strings.Contains(logs.String(), "skipping notifications") {
		t.Fatalf("logs: %s", logs.String())
	}
}

func TestRunStopsOnCancelAndFires(t *testing.T) {
	svc := meccaSvc(t)
	dh := ptime(t, svc, day, prayer.Dhuhr)
	clock := &fakeClock{now: dh.Add(-10 * time.Second)}
	rec := &recorder{name: "rec"}
	s := NewScheduler(svc, []Notifier{rec}, SchedulerOptions{Prayers: []prayer.Prayer{prayer.Dhuhr}, Clock: clock})
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	go func() { done <- s.Run(ctx) }()

	waitFor := func(cond func() bool) {
		t.Helper()
		for i := 0; i < 2000; i++ {
			if cond() {
				return
			}
			time.Sleep(time.Millisecond)
		}
		t.Fatal("timed out waiting")
	}
	waitFor(func() bool { return clock.pending() == 1 })
	clock.Advance(10 * time.Second)
	waitFor(func() bool { return len(rec.got()) == 1 })
	waitFor(func() bool { return clock.pending() == 1 })
	cancel()
	select {
	case err := <-done:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(5 * time.Second):
		t.Fatal("Run did not return after cancel")
	}
}

// The notifier's URL and token are secrets: nothing the scheduler logs
// may contain them.
func TestSecretsNeverLogged(t *testing.T) {
	svc := meccaSvc(t)
	dh := ptime(t, svc, day, prayer.Dhuhr)
	var logs bytes.Buffer
	log := slog.New(slog.NewTextHandler(&logs, &slog.HandlerOptions{Level: slog.LevelDebug}))
	const secret = "SUPERSECRETTOKEN"
	nn := NewNtfy("http://127.0.0.1:1/"+secret, secret, nil)
	fastRetries(nn)
	s := NewScheduler(svc, []Notifier{nn}, SchedulerOptions{
		Prayers: []prayer.Prayer{prayer.Dhuhr}, Clock: &fakeClock{now: dh}, Logger: log,
	})
	s.tick(context.Background())
	out := logs.String()
	if !strings.Contains(out, "notification failed") {
		t.Fatalf("expected failure log, got %q", out)
	}
	for _, bad := range []string{"SUPERSECRETTOKEN", "127.0.0.1", "http://"} {
		if strings.Contains(out, bad) {
			t.Fatalf("log leaks %q: %s", bad, out)
		}
	}
}

// Triggers that share one fire time must all be sent (they used to be
// dropped because lastFired was already equal to their fire time).
func TestSameInstantTriggersAllFire(t *testing.T) {
	svc := meccaSvc(t)
	sunset := ptime(t, svc, day, prayer.Sunset)
	maghrib := ptime(t, svc, day, prayer.Maghrib)
	if !sunset.Equal(maghrib) {
		t.Skipf("sunset %v and maghrib %v differ for this method", sunset, maghrib)
	}
	clock := &fakeClock{now: sunset}
	rec := &recorder{name: "a"}
	s := NewScheduler(svc, []Notifier{rec}, SchedulerOptions{Prayers: []prayer.Prayer{prayer.Sunset, prayer.Maghrib}, Clock: clock})
	s.tick(context.Background())
	s.tick(context.Background())
	got := rec.got()
	if len(got) != 2 || got[0].Prayer == got[1].Prayer {
		t.Fatalf("want sunset and maghrib once each, got %+v", got)
	}
}

// An offset trigger of one prayer can coincide with another prayer's trigger
// (fajr 10 minutes before equals imsak at the prayer time when imsak is
// fajr-10). Build that coincidence with Before offsets on the same prayer
// list and check nothing is lost.
func TestSameInstantAcrossOffsetsFiresAll(t *testing.T) {
	svc := meccaSvc(t)
	fajr := ptime(t, svc, day, prayer.Fajr)
	imsak := ptime(t, svc, day, prayer.Imsak)
	gap := int(fajr.Sub(imsak) / time.Minute)
	if gap <= 0 {
		t.Skip("imsak is not before fajr")
	}
	clock := &fakeClock{now: imsak}
	rec := &recorder{name: "a"}
	s := NewScheduler(svc, []Notifier{rec}, SchedulerOptions{
		Prayers: []prayer.Prayer{prayer.Imsak, prayer.Fajr}, Before: []int{0, gap}, Clock: clock})
	s.tick(context.Background())
	if n := len(rec.got()); n != 2 {
		t.Fatalf("want imsak@0 and fajr@-%d, got %d: %+v", gap, n, rec.got())
	}
}

func TestSameInstantRestartNoDuplicateNoLoss(t *testing.T) {
	svc := meccaSvc(t)
	sunset := ptime(t, svc, day, prayer.Sunset)
	if !sunset.Equal(ptime(t, svc, day, prayer.Maghrib)) {
		t.Skip("sunset and maghrib differ")
	}
	state := filepath.Join(t.TempDir(), "state.json")
	opts := func(c Clock) SchedulerOptions {
		return SchedulerOptions{Prayers: []prayer.Prayer{prayer.Sunset, prayer.Maghrib}, StatePath: state, Clock: c}
	}
	r1 := &recorder{name: "a"}
	s1 := NewScheduler(svc, []Notifier{r1}, opts(&fakeClock{now: sunset}))
	s1.tick(context.Background())
	if len(r1.got()) != 2 {
		t.Fatalf("first run sent %d", len(r1.got()))
	}
	r2 := &recorder{name: "a"}
	s2 := NewScheduler(svc, []Notifier{r2}, opts(&fakeClock{now: sunset.Add(20 * time.Second)}))
	s2.loadState()
	s2.tick(context.Background())
	if len(r2.got()) != 0 {
		t.Fatalf("duplicates after restart: %+v", r2.got())
	}
}

// A state file written before fired_keys existed must not cause a re-send of
// whatever fired at its timestamp.
func TestLegacyStateWithoutKeysDoesNotResend(t *testing.T) {
	svc := meccaSvc(t)
	dh := ptime(t, svc, day, prayer.Dhuhr)
	state := filepath.Join(t.TempDir(), "state.json")
	if err := os.WriteFile(state, []byte(`{"last_fired_at":"`+dh.UTC().Format(time.RFC3339)+`"}`), 0o600); err != nil {
		t.Fatal(err)
	}
	rec := &recorder{name: "a"}
	s := NewScheduler(svc, []Notifier{rec}, SchedulerOptions{
		Prayers: []prayer.Prayer{prayer.Dhuhr}, StatePath: state, Clock: &fakeClock{now: dh.Add(10 * time.Second)}})
	s.loadState()
	s.tick(context.Background())
	if len(rec.got()) != 0 {
		t.Fatalf("resent: %+v", rec.got())
	}
}
