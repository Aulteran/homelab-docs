package notify

import (
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestStateRoundTripAndPerms(t *testing.T) {
	p := filepath.Join(t.TempDir(), "state.json")
	ts := time.Date(2026, 3, 20, 12, 5, 0, 0, time.UTC)
	if err := saveState(p, ts, nil); err != nil {
		t.Fatal(err)
	}
	fi, err := os.Stat(p)
	if err != nil {
		t.Fatal(err)
	}
	if fi.Mode().Perm() != 0o600 {
		t.Fatalf("mode %v", fi.Mode().Perm())
	}
	got, _, err := loadState(p)
	if err != nil || !got.Equal(ts) {
		t.Fatalf("got %v %v", got, err)
	}
	entries, _ := os.ReadDir(filepath.Dir(p))
	if len(entries) != 1 {
		t.Fatalf("temp files left behind: %v", entries)
	}
}

func TestStateMissingAndCorrupt(t *testing.T) {
	dir := t.TempDir()
	if got, _, err := loadState(filepath.Join(dir, "none.json")); err != nil || !got.IsZero() {
		t.Fatalf("missing: %v %v", got, err)
	}
	if got, _, err := loadState(""); err != nil || !got.IsZero() {
		t.Fatal("empty path")
	}
	bad := filepath.Join(dir, "bad.json")
	_ = os.WriteFile(bad, []byte("{not json"), 0o600)
	if got, _, err := loadState(bad); err == nil || !got.IsZero() {
		t.Fatalf("corrupt: %v %v", got, err)
	}
	// Oversized file is rejected rather than read whole.
	big := filepath.Join(dir, "big.json")
	_ = os.WriteFile(big, make([]byte, maxStateSize+10), 0o600)
	if _, _, err := loadState(big); err == nil {
		t.Fatal("oversized state accepted")
	}
}

func TestSaveStateNoPathNoop(t *testing.T) {
	if err := saveState("", time.Now(), nil); err != nil {
		t.Fatal(err)
	}
	if err := saveState(filepath.Join(t.TempDir(), "missing-dir", "s.json"), time.Now(), nil); err == nil {
		t.Fatal("want error for missing dir")
	}
}
