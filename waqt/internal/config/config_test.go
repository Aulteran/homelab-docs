package config

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"strings"
	"testing"

	"github.com/Aulteran/homelab-docs/waqt/internal/prayer"
)

func env(kv map[string]string) func(string) (string, bool) {
	return func(k string) (string, bool) { v, ok := kv[k]; return v, ok }
}

func files(m map[string]string) func(string) ([]byte, error) {
	return func(p string) ([]byte, error) {
		if v, ok := m[p]; ok {
			return []byte(v), nil
		}
		return nil, fmt.Errorf("open %s: %w", p, os.ErrNotExist)
	}
}

var base = map[string]string{
	"WAQT_LATITUDE":  "21.4225",
	"WAQT_LONGITUDE": "39.8262",
	"WAQT_TIMEZONE":  "Asia/Riyadh",
}

func with(extra map[string]string) map[string]string {
	m := map[string]string{}
	for k, v := range base {
		m[k] = v
	}
	for k, v := range extra {
		m[k] = v
	}
	return m
}

func load(t *testing.T, e map[string]string, f map[string]string) (*Config, error) {
	t.Helper()
	return Load(env(e), files(f))
}

func mustLoad(t *testing.T, e map[string]string, f map[string]string) *Config {
	t.Helper()
	c, err := load(t, e, f)
	if err != nil {
		t.Fatalf("Load: %v", err)
	}
	return c
}

func TestDefaults(t *testing.T) {
	c := mustLoad(t, base, nil)
	if c.Method != "mwl" || c.Asr != "standard" || c.HighLat != "middle_of_night" ||
		c.Listen != "127.0.0.1:8080" || c.ICSDays != 30 || c.ICSEventMinutes != 10 ||
		c.WidgetTitle != "Prayer Times" || c.LogLevel != "info" || c.LogFormat != "text" ||
		c.Metrics || c.HijriOffset != 0 || c.Elevation != 0 || c.CORSOrigin != "" || c.StateFile != "" {
		t.Errorf("unexpected defaults: %+v", c)
	}
	if got := strings.Join(c.ICSPrayers, ","); got != "fajr,dhuhr,asr,maghrib,isha" {
		t.Errorf("ICSPrayers = %s", got)
	}
	if len(c.NotifyBefore) != 1 || c.NotifyBefore[0] != 0 || len(c.ICSAlarmMinutes) != 0 {
		t.Errorf("notify before/alarms = %v / %v", c.NotifyBefore, c.ICSAlarmMinutes)
	}
	if c.NotifyEnabled() || c.ICSTokenRequired() {
		t.Error("notifications and ICS token must be off by default")
	}
	if c.ListenPort() != "8080" {
		t.Errorf("ListenPort = %q", c.ListenPort())
	}
	p := c.Params()
	if p.Method.Key != "mwl" || p.Asr != prayer.AsrStandard || p.HighLat != prayer.HighLatMiddleOfNight {
		t.Errorf("Params = %+v", p)
	}
	loc := c.Location()
	if loc.Latitude != 21.4225 || loc.TZ == nil || loc.TZ.String() != "Asia/Riyadh" {
		t.Errorf("Location = %+v", loc)
	}
}

func TestRequiredFields(t *testing.T) {
	_, err := load(t, map[string]string{}, nil)
	if err == nil {
		t.Fatal("want error")
	}
	for _, name := range []string{"WAQT_LATITUDE", "WAQT_LONGITUDE", "WAQT_TIMEZONE"} {
		if !strings.Contains(err.Error(), name+": is required") {
			t.Errorf("missing %s message in %v", name, err)
		}
	}
}

const fileJSON = `{"latitude": 21.4225, "longitude": 39.8262, "timezone": "Asia/Riyadh",
 "location_name": "Mecca", "method": "umm_al_qura", "ics_days": 7, "adjust": {"fajr": 2},
 "notify_before": [10, 0]}`

func TestJSONFile(t *testing.T) {
	c := mustLoad(t, map[string]string{"WAQT_CONFIG": "/c.json"}, map[string]string{"/c.json": fileJSON})
	if c.Method != "umm_al_qura" || c.LocationName != "Mecca" || c.ICSDays != 7 || c.Adjust.Fajr != 2 {
		t.Errorf("file values not applied: %+v", c)
	}
	if c.Listen != "127.0.0.1:8080" {
		t.Errorf("file must keep defaults for absent keys, Listen = %q", c.Listen)
	}
	if len(c.NotifyBefore) != 2 {
		t.Errorf("NotifyBefore = %v", c.NotifyBefore)
	}
}

func TestEnvOverridesFile(t *testing.T) {
	c := mustLoad(t, map[string]string{
		"WAQT_CONFIG": "/c.json", "WAQT_METHOD": "ISNA", "WAQT_ICS_DAYS": "14", "WAQT_ADJUST_FAJR": "-3",
		"WAQT_LATITUDE": "30",
	}, map[string]string{"/c.json": fileJSON})
	if c.Method != "isna" || c.ICSDays != 14 || c.Adjust.Fajr != -3 || c.Latitude != 30 {
		t.Errorf("env did not override file: %+v", c)
	}
	if c.LocationName != "Mecca" {
		t.Error("untouched file values must survive")
	}
}

func TestJSONErrors(t *testing.T) {
	cases := map[string]struct {
		files map[string]string
		want  string
	}{
		"unknown field":  {map[string]string{"/c.json": `{"latitude": 1, "bogus": 2}`}, "bogus"},
		"secret in file": {map[string]string{"/c.json": `{"ntfy_url": "https://ntfy.example/x"}`}, "ntfy_url"},
		"malformed":      {map[string]string{"/c.json": `{`}, "invalid JSON"},
		"trailing":       {map[string]string{"/c.json": `{} {}`}, "unexpected data"},
		"missing file":   {nil, "cannot read config file"},
	}
	for name, tc := range cases {
		t.Run(name, func(t *testing.T) {
			_, err := load(t, map[string]string{"WAQT_CONFIG": "/c.json"}, tc.files)
			if err == nil || !strings.Contains(err.Error(), tc.want) || !strings.Contains(err.Error(), "WAQT_CONFIG") {
				t.Fatalf("err = %v, want mention of %q and WAQT_CONFIG", err, tc.want)
			}
		})
	}
}

func TestValidationRules(t *testing.T) {
	cases := []struct {
		name string
		env  map[string]string
		want string // substring of the error; "" = must load
	}{
		{"lat high", map[string]string{"WAQT_LATITUDE": "123"}, `WAQT_LATITUDE: must be between -90 and 90 (got "123")`},
		{"lat nan text", map[string]string{"WAQT_LATITUDE": "abc"}, `WAQT_LATITUDE: must be a number (got "abc")`},
		{"lat NaN word", map[string]string{"WAQT_LATITUDE": "NaN"}, "WAQT_LATITUDE: must be a number"},
		{"lng low", map[string]string{"WAQT_LONGITUDE": "-181"}, "WAQT_LONGITUDE: must be between -180 and 180"},
		{"lat edge ok", map[string]string{"WAQT_LATITUDE": "-90"}, ""},
		{"elevation neg", map[string]string{"WAQT_ELEVATION": "-1"}, "WAQT_ELEVATION: must be between 0 and 9000"},
		{"elevation high", map[string]string{"WAQT_ELEVATION": "9001"}, "WAQT_ELEVATION"},
		{"elevation ok", map[string]string{"WAQT_ELEVATION": "9000"}, ""},
		{"tz bad", map[string]string{"WAQT_TIMEZONE": "Mars/Base"}, `WAQT_TIMEZONE: unknown time zone (got "Mars/Base")`},
		{"name long", map[string]string{"WAQT_LOCATION_NAME": strings.Repeat("x", 65)}, "WAQT_LOCATION_NAME"},
		{"name 64 ok", map[string]string{"WAQT_LOCATION_NAME": strings.Repeat("é", 64)}, ""},
		{"method bad", map[string]string{"WAQT_METHOD": "nope"}, `WAQT_METHOD: must be one of`},
		{"asr bad", map[string]string{"WAQT_ASR": "maliki"}, "WAQT_ASR: must be one of standard, hanafi"},
		{"asr hanafi", map[string]string{"WAQT_ASR": "hanafi"}, ""},
		{"highlat bad", map[string]string{"WAQT_HIGH_LAT": "x"}, "WAQT_HIGH_LAT: must be one of"},
		{"adjust high", map[string]string{"WAQT_ADJUST_ISHA": "61"}, "WAQT_ADJUST_ISHA: must be between -60 and 60"},
		{"adjust low", map[string]string{"WAQT_ADJUST_IMSAK": "-61"}, "WAQT_ADJUST_IMSAK"},
		{"adjust fraction", map[string]string{"WAQT_ADJUST_FAJR": "1.5"}, `WAQT_ADJUST_FAJR: must be an integer (got "1.5")`},
		{"adjust midnight ok", map[string]string{"WAQT_ADJUST_MIDNIGHT": "-60"}, ""},
		{"hijri high", map[string]string{"WAQT_HIJRI_OFFSET": "3"}, "WAQT_HIJRI_OFFSET: must be between -2 and 2"},
		{"hijri ok", map[string]string{"WAQT_HIJRI_OFFSET": "-2"}, ""},
		{"listen no port", map[string]string{"WAQT_LISTEN": "localhost"}, "WAQT_LISTEN: must be host:port"},
		{"listen bad port", map[string]string{"WAQT_LISTEN": ":99999"}, "WAQT_LISTEN: port must be"},
		{"listen all ifaces", map[string]string{"WAQT_LISTEN": "0.0.0.0:8080"}, ""},
		{"listen bare port", map[string]string{"WAQT_LISTEN": ":9000"}, ""},
		{"bool bad", map[string]string{"WAQT_METRICS": "maybe"}, "WAQT_METRICS: must be a boolean"},
		{"bool ok", map[string]string{"WAQT_METRICS": "true"}, ""},
		{"widget long", map[string]string{"WAQT_WIDGET_TITLE": strings.Repeat("w", 41)}, "WAQT_WIDGET_TITLE"},
		{"ics days zero", map[string]string{"WAQT_ICS_DAYS": "0"}, "WAQT_ICS_DAYS: must be between 1 and 366"},
		{"ics days big", map[string]string{"WAQT_ICS_DAYS": "367"}, "WAQT_ICS_DAYS"},
		{"ics days ok", map[string]string{"WAQT_ICS_DAYS": "366"}, ""},
		{"ics prayer bad", map[string]string{"WAQT_ICS_PRAYERS": "fajr,zuhr"}, `WAQT_ICS_PRAYERS: unknown prayer "zuhr"`},
		{"ics prayer dup", map[string]string{"WAQT_ICS_PRAYERS": "fajr,fajr"}, "WAQT_ICS_PRAYERS: duplicate"},
		{"ics prayer extra ok", map[string]string{"WAQT_ICS_PRAYERS": " Fajr , sunrise ,midnight"}, ""},
		{"ics event zero", map[string]string{"WAQT_ICS_EVENT_MINUTES": "0"}, "WAQT_ICS_EVENT_MINUTES"},
		{"ics event big", map[string]string{"WAQT_ICS_EVENT_MINUTES": "121"}, "WAQT_ICS_EVENT_MINUTES"},
		{"alarm too many", map[string]string{"WAQT_ICS_ALARM_MINUTES": "0,5,10,15"}, "WAQT_ICS_ALARM_MINUTES: at most 3"},
		{"alarm range", map[string]string{"WAQT_ICS_ALARM_MINUTES": "121"}, "WAQT_ICS_ALARM_MINUTES: each value"},
		{"alarm nan", map[string]string{"WAQT_ICS_ALARM_MINUTES": "a"}, "WAQT_ICS_ALARM_MINUTES: must be a comma-separated list of integers"},
		{"alarm ok", map[string]string{"WAQT_ICS_ALARM_MINUTES": "0, 10, 120"}, ""},
		{"notify prayer bad", map[string]string{"WAQT_NOTIFY_PRAYERS": "x"}, "WAQT_NOTIFY_PRAYERS: unknown prayer"},
		{"notify before neg", map[string]string{"WAQT_NOTIFY_BEFORE": "-1"}, "WAQT_NOTIFY_BEFORE: each value"},
		{"notify before many", map[string]string{"WAQT_NOTIFY_BEFORE": "0,1,2,3"}, "WAQT_NOTIFY_BEFORE: at most 3"},
		{"ntfy url bad", map[string]string{"WAQT_NTFY_URL": "ftp://x/y"}, "WAQT_NTFY_URL: must be an http or https URL"},
		{"discord url bad", map[string]string{"WAQT_DISCORD_WEBHOOK_URL": "nope"}, "WAQT_DISCORD_WEBHOOK_URL: must be an http or https URL"},
		{"webhook url bad", map[string]string{"WAQT_WEBHOOK_URL": "file:///etc/passwd"}, "WAQT_WEBHOOK_URL: must be an http or https URL"},
		{"webhook url ok", map[string]string{"WAQT_WEBHOOK_URL": "http://hooks.local/x"}, ""},
		{"log level bad", map[string]string{"WAQT_LOG_LEVEL": "trace"}, "WAQT_LOG_LEVEL: must be one of debug, info, warn, error"},
		{"log format bad", map[string]string{"WAQT_LOG_FORMAT": "xml"}, "WAQT_LOG_FORMAT: must be one of text, json"},
		{"log json ok", map[string]string{"WAQT_LOG_FORMAT": "JSON", "WAQT_LOG_LEVEL": "DEBUG"}, ""},
		{"angle without custom", map[string]string{"WAQT_FAJR_ANGLE": "18"}, "WAQT_FAJR_ANGLE: is only valid with WAQT_METHOD=custom"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			_, err := load(t, with(tc.env), nil)
			if tc.want == "" {
				if err != nil {
					t.Fatalf("want success, got %v", err)
				}
				return
			}
			if err == nil || !strings.Contains(err.Error(), tc.want) {
				t.Fatalf("err = %v, want substring %q", err, tc.want)
			}
		})
	}
}

func TestErrorsAreJoined(t *testing.T) {
	_, err := load(t, map[string]string{
		"WAQT_LATITUDE": "123", "WAQT_LONGITUDE": "x", "WAQT_TIMEZONE": "Nope/Nope", "WAQT_METHOD": "zzz",
		"WAQT_LOG_LEVEL": "loud",
	}, nil)
	if err == nil {
		t.Fatal("want error")
	}
	var j interface{ Unwrap() []error }
	if !errors.As(err, &j) {
		t.Fatalf("error is not a joined error: %T", err)
	}
	if n := len(j.Unwrap()); n < 5 {
		t.Errorf("joined %d errors, want at least 5: %v", n, err)
	}
	for _, s := range []string{"WAQT_LATITUDE", "WAQT_LONGITUDE", "WAQT_TIMEZONE", "WAQT_METHOD", "WAQT_LOG_LEVEL"} {
		if !strings.Contains(err.Error(), s) {
			t.Errorf("error lacks %s: %v", s, err)
		}
	}
}

func TestCustomMethod(t *testing.T) {
	c := mustLoad(t, with(map[string]string{"WAQT_METHOD": "custom", "WAQT_FAJR_ANGLE": "16", "WAQT_ISHA_ANGLE": "14.5"}), nil)
	p := c.Params()
	if p.Method.Key != "custom" || p.Method.Fajr != 16 || p.Method.Isha.IsMinutes || p.Method.Isha.Degrees != 14.5 {
		t.Errorf("custom angles Params = %+v", p.Method)
	}
	if _, err := prayer.Compute(c.Location(), prayer.Date{Year: 2026, Month: 3, Day: 20}, p); err != nil {
		t.Errorf("Compute with custom method: %v", err)
	}

	c = mustLoad(t, with(map[string]string{"WAQT_METHOD": "custom", "WAQT_FAJR_ANGLE": "18", "WAQT_ISHA_MINUTES": "90"}), nil)
	if p := c.Params(); !p.Method.Isha.IsMinutes || p.Method.Isha.Minutes != 90 {
		t.Errorf("custom minutes Params = %+v", p.Method)
	}

	bad := []struct {
		name string
		env  map[string]string
		want string
	}{
		{"none", map[string]string{}, "WAQT_FAJR_ANGLE: is required"},
		{"no isha", map[string]string{"WAQT_FAJR_ANGLE": "18"}, "WAQT_ISHA_ANGLE or WAQT_ISHA_MINUTES is required"},
		{"both isha", map[string]string{"WAQT_FAJR_ANGLE": "18", "WAQT_ISHA_ANGLE": "17", "WAQT_ISHA_MINUTES": "90"}, "not both"},
		{"fajr 31", map[string]string{"WAQT_FAJR_ANGLE": "31", "WAQT_ISHA_ANGLE": "17"}, "WAQT_FAJR_ANGLE: must be greater than 0 and at most 30"},
		{"fajr neg", map[string]string{"WAQT_FAJR_ANGLE": "-1", "WAQT_ISHA_ANGLE": "17"}, "WAQT_FAJR_ANGLE"},
		{"isha 31", map[string]string{"WAQT_FAJR_ANGLE": "18", "WAQT_ISHA_ANGLE": "31"}, "WAQT_ISHA_ANGLE: must be greater than 0 and at most 30"},
		{"minutes 181", map[string]string{"WAQT_FAJR_ANGLE": "18", "WAQT_ISHA_MINUTES": "181"}, "WAQT_ISHA_MINUTES: must be greater than 0 and at most 180"},
		{"minutes neg", map[string]string{"WAQT_FAJR_ANGLE": "18", "WAQT_ISHA_MINUTES": "-5"}, "WAQT_ISHA_MINUTES"},
	}
	for _, tc := range bad {
		t.Run(tc.name, func(t *testing.T) {
			e := with(tc.env)
			e["WAQT_METHOD"] = "custom"
			_, err := load(t, e, nil)
			if err == nil || !strings.Contains(err.Error(), tc.want) {
				t.Fatalf("err = %v, want %q", err, tc.want)
			}
		})
	}
}

func TestParamsMapping(t *testing.T) {
	c := mustLoad(t, with(map[string]string{
		"WAQT_METHOD": "tehran", "WAQT_ASR": "hanafi", "WAQT_HIGH_LAT": "angle_based",
		"WAQT_ADJUST_FAJR": "2", "WAQT_ADJUST_ISHA": "-4", "WAQT_ELEVATION": "300",
	}), nil)
	p := c.Params()
	if p.Method.Key != "tehran" || p.Asr != prayer.AsrHanafi || p.HighLat != prayer.HighLatAngleBased ||
		p.Adjust.Fajr != 2 || p.Adjust.Isha != -4 {
		t.Errorf("Params = %+v", p)
	}
	if c.Location().Elevation != 300 {
		t.Error("elevation not passed to Location")
	}
	for key, want := range map[string]prayer.HighLatRule{"none": prayer.HighLatNone, "one_seventh": prayer.HighLatOneSeventh} {
		c := mustLoad(t, with(map[string]string{"WAQT_HIGH_LAT": key}), nil)
		if c.Params().HighLat != want {
			t.Errorf("high_lat %s -> %v", key, c.Params().HighLat)
		}
	}
	ps := c.ICSPrayerSet()
	if len(ps) != 5 || ps[0] != prayer.Fajr || ps[4] != prayer.Isha {
		t.Errorf("ICSPrayerSet = %v", ps)
	}
	if len(c.NotifyPrayerSet()) != 5 {
		t.Errorf("NotifyPrayerSet = %v", c.NotifyPrayerSet())
	}
}

func TestEveryBuiltinMethodAccepted(t *testing.T) {
	for _, k := range prayer.MethodKeys() {
		if k == "custom" {
			continue
		}
		c := mustLoad(t, with(map[string]string{"WAQT_METHOD": k}), nil)
		if _, err := prayer.Compute(c.Location(), prayer.Date{Year: 2026, Month: 3, Day: 20}, c.Params()); err != nil {
			t.Errorf("%s: %v", k, err)
		}
	}
}

func TestHighLatitudeWarning(t *testing.T) {
	c := mustLoad(t, with(map[string]string{"WAQT_LATITUDE": "61"}), nil)
	if len(c.Warnings) != 1 || !strings.Contains(c.Warnings[0], "WAQT_LATITUDE") {
		t.Errorf("Warnings = %v", c.Warnings)
	}
	if c := mustLoad(t, base, nil); len(c.Warnings) != 0 {
		t.Errorf("unexpected warnings %v", c.Warnings)
	}
}

func TestSecretsFromEnvAndFile(t *testing.T) {
	c := mustLoad(t, with(map[string]string{
		"WAQT_ICS_TOKEN":             "ics-secret",
		"WAQT_NTFY_URL_FILE":         "/run/secrets/ntfy",
		"WAQT_NTFY_TOKEN_FILE":       "/run/secrets/ntfytok",
		"WAQT_DISCORD_WEBHOOK_URL":   "https://discord.example/api/webhooks/1/abc",
		"WAQT_WEBHOOK_URL":           "https://hooks.example/path",
		"WAQT_WEBHOOK_TOKEN_FILE":    "/run/secrets/wh",
		"WAQT_ICS_TOKEN_FILE_UNUSED": "x",
	}), map[string]string{
		"/run/secrets/ntfy":    "https://ntfy.example/topic-secret\n",
		"/run/secrets/ntfytok": "  tk_abc  \r\n",
		"/run/secrets/wh":      "wh-secret\n",
	})
	if c.ICSToken != "ics-secret" || c.NtfyURL != "https://ntfy.example/topic-secret" ||
		c.NtfyToken != "tk_abc" || c.WebhookToken != "wh-secret" {
		t.Errorf("secrets not resolved: %+v", c)
	}
	if !c.NotifyEnabled() || !c.ICSTokenRequired() {
		t.Error("NotifyEnabled/ICSTokenRequired should be true")
	}
}

func TestNotifyEnabledPerTarget(t *testing.T) {
	for k, v := range map[string]string{
		"WAQT_NTFY_URL":            "https://ntfy.example/t",
		"WAQT_DISCORD_WEBHOOK_URL": "https://discord.example/w",
		"WAQT_WEBHOOK_URL":         "https://hooks.example/w",
	} {
		if c := mustLoad(t, with(map[string]string{k: v}), nil); !c.NotifyEnabled() {
			t.Errorf("%s alone should enable notifications", k)
		}
	}
	// A token alone is not a target.
	if c := mustLoad(t, with(map[string]string{"WAQT_NTFY_TOKEN": "x"}), nil); c.NotifyEnabled() {
		t.Error("token alone must not enable notifications")
	}
}

func TestSecretBothSetIsError(t *testing.T) {
	for _, name := range []string{"WAQT_ICS_TOKEN", "WAQT_NTFY_URL", "WAQT_NTFY_TOKEN", "WAQT_DISCORD_WEBHOOK_URL", "WAQT_WEBHOOK_TOKEN"} {
		t.Run(name, func(t *testing.T) {
			val := "https://x.example/secretvalue"
			_, err := load(t, with(map[string]string{name: val, name + "_FILE": "/s"}), map[string]string{"/s": val})
			if err == nil || !strings.Contains(err.Error(), name+": set both") {
				t.Fatalf("err = %v", err)
			}
			if strings.Contains(err.Error(), "secretvalue") {
				t.Errorf("error leaks secret: %v", err)
			}
		})
	}
}

func TestSecretFileErrors(t *testing.T) {
	_, err := load(t, with(map[string]string{"WAQT_NTFY_URL_FILE": "/missing"}), nil)
	if err == nil || !strings.Contains(err.Error(), "WAQT_NTFY_URL_FILE: cannot read secret file") {
		t.Fatalf("err = %v", err)
	}
}

func TestSecretURLErrorsDoNotLeak(t *testing.T) {
	const secret = "ftp://leaky.example/SUPERSECRETTOPIC"
	_, err := load(t, with(map[string]string{"WAQT_NTFY_URL": secret, "WAQT_DISCORD_WEBHOOK_URL": secret}), nil)
	if err == nil {
		t.Fatal("want error")
	}
	if strings.Contains(err.Error(), "SUPERSECRETTOPIC") {
		t.Errorf("error leaks secret URL: %v", err)
	}
}

func TestRedactedNeverContainsSecrets(t *testing.T) {
	secrets := []string{"ics-secret-1", "https://ntfy.example/topic-secret-2", "ntfy-token-3",
		"https://discord.example/api/webhooks/4/secret-4", "webhook-token-5"}
	c := mustLoad(t, with(map[string]string{
		"WAQT_ICS_TOKEN": secrets[0], "WAQT_NTFY_URL": secrets[1], "WAQT_NTFY_TOKEN": secrets[2],
		"WAQT_DISCORD_WEBHOOK_URL": secrets[3], "WAQT_WEBHOOK_TOKEN": secrets[4],
		"WAQT_WEBHOOK_URL": "https://user:pw-secret-6@hooks.example/path?key=secret-7",
	}), nil)
	r := c.Redacted()
	dump := fmt.Sprintf("%v %#v", r, r)
	for _, s := range append(secrets, "pw-secret-6", "secret-7", "secret-4") {
		if strings.Contains(dump, s) {
			t.Errorf("Redacted() leaks %q: %s", s, dump)
		}
	}
	for _, k := range []string{"ics_token", "ntfy_url", "ntfy_token", "discord_webhook_url", "webhook_token"} {
		if r[k] != "***set***" {
			t.Errorf("%s = %v, want ***set***", k, r[k])
		}
	}
	if r["webhook_url"] != "https://hooks.example" {
		t.Errorf("webhook_url = %v", r["webhook_url"])
	}
	if r["latitude"] != 21.4225 || r["method"] != "mwl" || r["notify_enabled"] != true {
		t.Errorf("non-secret values missing: %v", r)
	}
	// Unset secrets show as empty.
	if r2 := mustLoad(t, base, nil).Redacted(); r2["ntfy_url"] != "" || r2["ics_token"] != "" {
		t.Errorf("unset secrets should be empty: %v", r2)
	}
}

func TestEmptyEnvCountsAsUnset(t *testing.T) {
	c := mustLoad(t, with(map[string]string{"WAQT_METHOD": "", "WAQT_ICS_DAYS": " ", "WAQT_NTFY_URL": ""}), nil)
	if c.Method != "mwl" || c.ICSDays != 30 || c.NtfyURL != "" {
		t.Errorf("empty values should be ignored: %+v", c)
	}
}

func TestExampleFilesLoad(t *testing.T) {
	data, err := os.ReadFile("../../examples/waqt.example.json")
	if err != nil {
		t.Fatal(err)
	}
	c := mustLoad(t, map[string]string{"WAQT_CONFIG": "/ex.json"}, map[string]string{"/ex.json": string(data)})
	if c.Method != "umm_al_qura" || c.Timezone != "Asia/Riyadh" || c.LocationName != "Mecca" {
		t.Errorf("example JSON: %+v", c)
	}

	envData, err := os.ReadFile("../../examples/waqt.env.example")
	if err != nil {
		t.Fatal(err)
	}
	e := map[string]string{}
	for _, line := range strings.Split(string(envData), "\n") {
		line = strings.TrimSpace(line)
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		k, v, ok := strings.Cut(line, "=")
		if !ok {
			t.Fatalf("bad env example line %q", line)
		}
		e[k] = v
	}
	if c := mustLoad(t, e, nil); c.Method != "umm_al_qura" {
		t.Errorf("example env: %+v", c)
	}

	// Every commented-out assignment must also be a valid, non-conflicting
	// setting by itself (except the custom-only angles).
	for _, line := range strings.Split(string(envData), "\n") {
		line = strings.TrimSpace(strings.TrimPrefix(strings.TrimSpace(line), "#"))
		k, v, ok := strings.Cut(line, "=")
		if !ok || !strings.HasPrefix(k, "WAQT_") || v == "" || strings.HasSuffix(k, "_FILE") ||
			k == "WAQT_FAJR_ANGLE" || k == "WAQT_ISHA_ANGLE" || k == "WAQT_ISHA_MINUTES" {
			continue
		}
		e2 := with(map[string]string{k: v})
		if _, err := load(t, e2, nil); err != nil {
			t.Errorf("example %s=%s: %v", k, v, err)
		}
	}
}

func TestEmptySecretFileVarIsError(t *testing.T) {
	for _, name := range []string{"WAQT_ICS_TOKEN", "WAQT_NTFY_URL", "WAQT_NTFY_TOKEN", "WAQT_DISCORD_WEBHOOK_URL", "WAQT_WEBHOOK_URL", "WAQT_WEBHOOK_TOKEN"} {
		_, err := load(t, with(map[string]string{name + "_FILE": ""}), nil)
		if err == nil || !strings.Contains(err.Error(), name+"_FILE: is set but empty") {
			t.Errorf("%s_FILE empty: err = %v", name, err)
		}
		_, err = load(t, with(map[string]string{name + "_FILE": "/s"}), map[string]string{"/s": " \n"})
		if err == nil || !strings.Contains(err.Error(), name+"_FILE: secret file") || !strings.Contains(err.Error(), "is empty") {
			t.Errorf("%s_FILE with blank content: err = %v", name, err)
		}
	}
}

func TestWebhookURLFromFileAndNotInJSON(t *testing.T) {
	c := mustLoad(t, with(map[string]string{"WAQT_WEBHOOK_URL_FILE": "/s"}), map[string]string{"/s": "https://hooks.example/x\n"})
	if c.WebhookURL != "https://hooks.example/x" {
		t.Errorf("WebhookURL = %q", c.WebhookURL)
	}
	b, err := json.Marshal(c)
	if err != nil || strings.Contains(string(b), "hooks.example") {
		t.Errorf("webhook URL must not be serialised: %s %v", b, err)
	}
	_, err = load(t, with(map[string]string{"WAQT_CONFIG": "/c.json"}), map[string]string{"/c.json": `{"webhook_url":"https://hooks.example/x"}`})
	if err == nil {
		t.Error("webhook_url must no longer be accepted in the JSON file")
	}
}

func TestTokenWarnings(t *testing.T) {
	has := func(c *Config, sub string) bool {
		for _, w := range c.Warnings {
			if strings.Contains(w, sub) {
				return true
			}
		}
		return false
	}
	if c := mustLoad(t, with(map[string]string{"WAQT_LISTEN": "0.0.0.0:8080"}), nil); !has(c, "WAQT_ICS_TOKEN is not set") {
		t.Errorf("want unset-token warning on 0.0.0.0: %v", c.Warnings)
	}
	if c := mustLoad(t, with(map[string]string{"WAQT_LISTEN": ":8080"}), nil); !has(c, "WAQT_ICS_TOKEN is not set") {
		t.Errorf("want unset-token warning on empty host: %v", c.Warnings)
	}
	for _, l := range []string{"127.0.0.1:8080", "[::1]:8080", "localhost:8080"} {
		if c := mustLoad(t, with(map[string]string{"WAQT_LISTEN": l}), nil); has(c, "WAQT_ICS_TOKEN") {
			t.Errorf("%s: no token warning expected: %v", l, c.Warnings)
		}
	}
	c := mustLoad(t, with(map[string]string{"WAQT_ICS_TOKEN": "short"}), nil)
	if !has(c, "only 5 characters") || strings.Contains(strings.Join(c.Warnings, " "), "short\"") {
		t.Errorf("short token warning: %v", c.Warnings)
	}
	if c := mustLoad(t, with(map[string]string{"WAQT_ICS_TOKEN": "0123456789abcdef", "WAQT_LISTEN": "0.0.0.0:8080"}), nil); has(c, "WAQT_ICS_TOKEN") {
		t.Errorf("16 char token should not warn: %v", c.Warnings)
	}
}

func TestAPICoordDecimals(t *testing.T) {
	if c := mustLoad(t, base, nil); c.APICoordDecimals != 2 {
		t.Errorf("default = %d, want 2", c.APICoordDecimals)
	}
	if c := mustLoad(t, with(map[string]string{"WAQT_API_COORD_DECIMALS": "0"}), nil); c.APICoordDecimals != 0 {
		t.Errorf("0 must be accepted, got %d", c.APICoordDecimals)
	}
	for _, v := range []string{"-1", "7", "x"} {
		if _, err := load(t, with(map[string]string{"WAQT_API_COORD_DECIMALS": v}), nil); err == nil || !strings.Contains(err.Error(), "WAQT_API_COORD_DECIMALS") {
			t.Errorf("%q: err = %v", v, err)
		}
	}
}

func TestControlCharsRejected(t *testing.T) {
	for _, name := range []string{"WAQT_WIDGET_TITLE", "WAQT_CORS_ORIGIN"} {
		_, err := load(t, with(map[string]string{name: "a\r\nb"}), nil)
		if err == nil || !strings.Contains(err.Error(), name+": must not contain control characters") {
			t.Errorf("%s: err = %v", name, err)
		}
	}
}
