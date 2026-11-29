package main

import (
	"bytes"
	"encoding/json"
	"strings"
	"testing"

	"github.com/Aulteran/homelab-docs/waqt/internal/server"
)

func meccaEnv(t *testing.T) {
	t.Helper()
	t.Setenv("WAQT_LATITUDE", "21.4225")
	t.Setenv("WAQT_LONGITUDE", "39.8262")
	t.Setenv("WAQT_TIMEZONE", "Asia/Riyadh")
	t.Setenv("WAQT_METHOD", "umm_al_qura")
	t.Setenv("WAQT_LOCATION_NAME", "Mecca")
}

func runCLI(args ...string) (int, string, string) {
	var out, errb bytes.Buffer
	code := run(args, &out, &errb)
	return code, out.String(), errb.String()
}

func TestTimesTable(t *testing.T) {
	meccaEnv(t)
	code, out, errs := runCLI("times", "-date", "2026-03-20")
	if code != 0 {
		t.Fatalf("code %d: %s", code, errs)
	}
	for _, want := range []string{"Mecca", "1 Shawwal 1447 AH", "Fajr", "Dhuhr", "Asr", "Maghrib", "Isha", "Midnight", "(+1 day)"} {
		if !strings.Contains(out, want) {
			t.Errorf("output missing %q:\n%s", want, out)
		}
	}
	if rows := strings.Count(out, ":"); rows < 6 {
		t.Errorf("want at least 6 time rows:\n%s", out)
	}
}

func TestTimesJSON(t *testing.T) {
	meccaEnv(t)
	code, out, errs := runCLI("times", "-date", "2026-03-20", "-json")
	if code != 0 {
		t.Fatalf("code %d: %s", code, errs)
	}
	var v struct {
		Date    string            `json:"date"`
		Method  string            `json:"method"`
		Timings map[string]string `json:"timings"`
	}
	if err := json.Unmarshal([]byte(out), &v); err != nil {
		t.Fatal(err)
	}
	if v.Date != "2026-03-20" || v.Method != "umm_al_qura" || len(v.Timings) != 9 {
		t.Errorf("unexpected JSON %+v", v)
	}
	if !strings.HasSuffix(v.Timings["fajr"], "+03:00") {
		t.Errorf("fajr %q not in Riyadh zone", v.Timings["fajr"])
	}
}

func TestTimesErrors(t *testing.T) {
	meccaEnv(t)
	if code, _, errs := runCLI("times", "-date", "2026-2-1"); code != 2 || !strings.Contains(errs, "-date") {
		t.Errorf("bad date: code %d, %q", code, errs)
	}
	t.Setenv("WAQT_LATITUDE", "123")
	if code, _, errs := runCLI("times"); code != 1 || !strings.Contains(errs, "WAQT_LATITUDE") {
		t.Errorf("bad config: code %d, %q", code, errs)
	}
}

func TestTimesPolar(t *testing.T) {
	meccaEnv(t)
	t.Setenv("WAQT_LATITUDE", "78")
	t.Setenv("WAQT_METHOD", "mwl")
	if code, _, errs := runCLI("times", "-date", "2026-06-21"); code != 1 || !strings.Contains(errs, "sun does not rise") {
		t.Errorf("polar: code %d, %q", code, errs)
	}
}

func TestCheckConfig(t *testing.T) {
	meccaEnv(t)
	t.Setenv("WAQT_NTFY_URL", "https://ntfy.example/super-secret-topic")
	code, out, errs := runCLI("check-config")
	if code != 0 {
		t.Fatalf("code %d: %s", code, errs)
	}
	if !strings.Contains(out, "umm_al_qura") || !strings.Contains(out, "***set***") {
		t.Errorf("unexpected output:\n%s", out)
	}
	if strings.Contains(out, "super-secret-topic") || strings.Contains(errs, "super-secret-topic") {
		t.Error("secret leaked")
	}
}

func TestCheckConfigInvalidAndWarnings(t *testing.T) {
	t.Setenv("WAQT_LATITUDE", "")
	t.Setenv("WAQT_LONGITUDE", "")
	t.Setenv("WAQT_TIMEZONE", "")
	if code, _, errs := runCLI("check-config"); code != 1 || !strings.Contains(errs, "WAQT_TIMEZONE") {
		t.Errorf("invalid: code %d, %q", code, errs)
	}

	meccaEnv(t)
	t.Setenv("WAQT_LATITUDE", "61")
	t.Setenv("WAQT_METHOD", "mwl")
	code, _, errs := runCLI("check-config")
	if code != 0 || !strings.Contains(errs, "warning") {
		t.Errorf("warning: code %d, %q", code, errs)
	}
}

func TestTimesJSONMatchesServerShape(t *testing.T) {
	meccaEnv(t)
	_, out, _ := runCLI("times", "-date", "2026-03-20", "-json")
	var d server.DayResponse
	dec := json.NewDecoder(strings.NewReader(out))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&d); err != nil {
		t.Fatal(err)
	}
	if d.Location.Name != "Mecca" || d.Hijri.Formatted != "1 Shawwal 1447 AH" || d.Timings.Isha == "" {
		t.Errorf("unexpected %+v", d)
	}
	if strings.Index(out, `"imsak"`) > strings.Index(out, `"fajr"`) {
		t.Error("timings should be in prayer order, not alphabetical")
	}
}
