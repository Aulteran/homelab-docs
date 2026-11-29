package notify

import (
	"encoding/json"
	"errors"
	"io"
	"os"
	"path/filepath"
	"time"
)

const maxStateSize = 64 << 10

type stateFile struct {
	LastFiredAt time.Time `json:"last_fired_at"`
	// FiredKeys lists the triggers already sent whose fire time equals
	// LastFiredAt, so several triggers sharing one instant all get sent
	// exactly once across restarts. Absent in files from older versions.
	FiredKeys []string `json:"fired_keys,omitempty"`
}

// loadState reads the last-fired time and the keys fired at that instant. A missing file is not an error (zero
// time). A corrupt or unreadable file returns the zero time and an error the
// caller should log before starting fresh.
func loadState(path string) (time.Time, []string, error) {
	if path == "" {
		return time.Time{}, nil, nil
	}
	f, err := os.Open(path)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return time.Time{}, nil, nil
		}
		return time.Time{}, nil, errors.New("cannot read state file")
	}
	defer f.Close()
	data, err := io.ReadAll(io.LimitReader(f, maxStateSize+1))
	if err != nil || len(data) > maxStateSize {
		return time.Time{}, nil, errors.New("cannot read state file")
	}
	var s stateFile
	if err := json.Unmarshal(data, &s); err != nil {
		return time.Time{}, nil, errors.New("state file is corrupt")
	}
	return s.LastFiredAt, s.FiredKeys, nil
}

// saveState writes the state atomically (temp file in the same directory,
// fsync, rename) with mode 0600. An empty path is a no-op.
func saveState(path string, t time.Time, keys []string) error {
	if path == "" {
		return nil
	}
	data, err := json.Marshal(stateFile{LastFiredAt: t.UTC(), FiredKeys: keys})
	if err != nil {
		return err
	}
	tmp, err := os.CreateTemp(filepath.Dir(path), ".waqt-state-*")
	if err != nil {
		return err
	}
	name := tmp.Name()
	cleanup := func() { _ = os.Remove(name) }
	if err := tmp.Chmod(0o600); err != nil {
		tmp.Close()
		cleanup()
		return err
	}
	if _, err := tmp.Write(append(data, '\n')); err != nil {
		tmp.Close()
		cleanup()
		return err
	}
	if err := tmp.Sync(); err != nil {
		tmp.Close()
		cleanup()
		return err
	}
	if err := tmp.Close(); err != nil {
		cleanup()
		return err
	}
	if err := os.Rename(name, path); err != nil {
		cleanup()
		return err
	}
	return nil
}
