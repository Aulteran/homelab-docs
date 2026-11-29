package config

import (
	"fmt"
	"math"
	"strconv"
	"strings"
)

// envReader reads WAQT_* variables and records every problem instead of
// stopping at the first. Empty values count as unset so that compose files
// with `WAQT_X=` behave as if the variable were absent.
type envReader struct {
	lookup   func(string) (string, bool)
	readFile func(string) ([]byte, error)
	errs     []error
}

func (r *envReader) get(name string) (string, bool) {
	if r.lookup == nil {
		return "", false
	}
	v, ok := r.lookup(name)
	v = strings.TrimSpace(v)
	if !ok || v == "" {
		return "", false
	}
	return v, true
}

// reported tells whether a problem was already recorded for variable name.
func (r *envReader) reported(name string) bool {
	for _, e := range r.errs {
		if strings.HasPrefix(e.Error(), name+": ") {
			return true
		}
	}
	return false
}

func (r *envReader) fail(name, format string, args ...any) {
	r.errs = append(r.errs, fmt.Errorf("%s: %s", name, fmt.Sprintf(format, args...)))
}

func (r *envReader) str(name string, dst *string) {
	if v, ok := r.get(name); ok {
		*dst = v
	}
}

func (r *envReader) float(name string, dst *float64) {
	v, ok := r.get(name)
	if !ok {
		return
	}
	f, err := strconv.ParseFloat(v, 64)
	if err != nil || math.IsNaN(f) || math.IsInf(f, 0) {
		r.fail(name, "must be a number (got %q)", v)
		return
	}
	*dst = f
}

func (r *envReader) integer(name string, dst *int) {
	v, ok := r.get(name)
	if !ok {
		return
	}
	n, err := strconv.Atoi(v)
	if err != nil {
		r.fail(name, "must be an integer (got %q)", v)
		return
	}
	*dst = n
}

func (r *envReader) boolean(name string, dst *bool) {
	v, ok := r.get(name)
	if !ok {
		return
	}
	b, err := strconv.ParseBool(v)
	if err != nil {
		r.fail(name, "must be a boolean such as true or false (got %q)", v)
		return
	}
	*dst = b
}

// list parses a comma-separated string list (lower-cased, empty items dropped).
func (r *envReader) list(name string, dst *[]string) {
	v, ok := r.get(name)
	if !ok {
		return
	}
	out := []string{}
	for _, part := range strings.Split(v, ",") {
		if p := strings.ToLower(strings.TrimSpace(part)); p != "" {
			out = append(out, p)
		}
	}
	*dst = out
}

func (r *envReader) intList(name string, dst *[]int) {
	v, ok := r.get(name)
	if !ok {
		return
	}
	out := []int{}
	for _, part := range strings.Split(v, ",") {
		p := strings.TrimSpace(part)
		if p == "" {
			continue
		}
		n, err := strconv.Atoi(p)
		if err != nil {
			r.fail(name, "must be a comma-separated list of integers (got %q)", v)
			return
		}
		out = append(out, n)
	}
	*dst = out
}

// secret reads NAME or NAME_FILE (never both). File contents are trimmed.
// Error messages never include the secret value.
func (r *envReader) secret(name string, dst *string) {
	direct, hasDirect := r.get(name)
	fileVar := name + "_FILE"
	path, hasFile := r.get(fileVar)
	if !hasFile && r.lookup != nil {
		// Set but empty: do not treat it as unset, or a typo in a compose
		// file would silently run without the secret.
		if _, ok := r.lookup(fileVar); ok {
			r.fail(fileVar, "is set but empty; give a file path or remove it")
			return
		}
	}
	switch {
	case hasDirect && hasFile:
		r.fail(name, "set both %s and %s; use only one", name, fileVar)
	case hasDirect:
		*dst = direct
	case hasFile:
		if r.readFile == nil {
			r.fail(fileVar, "cannot read secret file")
			return
		}
		data, err := r.readFile(path)
		if err != nil {
			r.fail(fileVar, "cannot read secret file %q: %v", path, err)
			return
		}
		v := strings.TrimSpace(string(data))
		if v == "" {
			r.fail(fileVar, "secret file %q is empty", path)
			return
		}
		*dst = v
	}
}

// apply overlays the environment onto c.
func (r *envReader) apply(c *Config) {
	r.float("WAQT_LATITUDE", &c.Latitude)
	r.float("WAQT_LONGITUDE", &c.Longitude)
	r.float("WAQT_ELEVATION", &c.Elevation)
	r.str("WAQT_TIMEZONE", &c.Timezone)
	r.str("WAQT_LOCATION_NAME", &c.LocationName)

	r.str("WAQT_METHOD", &c.Method)
	c.Method = strings.ToLower(c.Method)
	r.float("WAQT_FAJR_ANGLE", &c.FajrAngle)
	r.float("WAQT_ISHA_ANGLE", &c.IshaAngle)
	r.float("WAQT_ISHA_MINUTES", &c.IshaMinutes)
	r.str("WAQT_ASR", &c.Asr)
	r.str("WAQT_HIGH_LAT", &c.HighLat)
	c.Asr, c.HighLat = strings.ToLower(c.Asr), strings.ToLower(c.HighLat)
	for _, a := range []struct {
		name string
		dst  *int
	}{
		{"WAQT_ADJUST_IMSAK", &c.Adjust.Imsak}, {"WAQT_ADJUST_FAJR", &c.Adjust.Fajr},
		{"WAQT_ADJUST_SUNRISE", &c.Adjust.Sunrise}, {"WAQT_ADJUST_DHUHR", &c.Adjust.Dhuhr},
		{"WAQT_ADJUST_ASR", &c.Adjust.Asr}, {"WAQT_ADJUST_MAGHRIB", &c.Adjust.Maghrib},
		{"WAQT_ADJUST_ISHA", &c.Adjust.Isha}, {"WAQT_ADJUST_MIDNIGHT", &c.Adjust.Midnight},
	} {
		r.integer(a.name, a.dst)
	}
	r.integer("WAQT_HIJRI_OFFSET", &c.HijriOffset)

	r.str("WAQT_LISTEN", &c.Listen)
	r.str("WAQT_CORS_ORIGIN", &c.CORSOrigin)
	r.boolean("WAQT_METRICS", &c.Metrics)
	r.str("WAQT_WIDGET_TITLE", &c.WidgetTitle)
	r.integer("WAQT_API_COORD_DECIMALS", &c.APICoordDecimals)

	r.integer("WAQT_ICS_DAYS", &c.ICSDays)
	r.list("WAQT_ICS_PRAYERS", &c.ICSPrayers)
	r.integer("WAQT_ICS_EVENT_MINUTES", &c.ICSEventMinutes)
	r.intList("WAQT_ICS_ALARM_MINUTES", &c.ICSAlarmMinutes)
	r.secret("WAQT_ICS_TOKEN", &c.ICSToken)

	r.list("WAQT_NOTIFY_PRAYERS", &c.NotifyPrayers)
	r.intList("WAQT_NOTIFY_BEFORE", &c.NotifyBefore)
	r.secret("WAQT_NTFY_URL", &c.NtfyURL)
	r.secret("WAQT_NTFY_TOKEN", &c.NtfyToken)
	r.secret("WAQT_DISCORD_WEBHOOK_URL", &c.DiscordWebhookURL)
	r.secret("WAQT_WEBHOOK_URL", &c.WebhookURL)
	r.secret("WAQT_WEBHOOK_TOKEN", &c.WebhookToken)
	r.str("WAQT_STATE_FILE", &c.StateFile)

	r.str("WAQT_LOG_LEVEL", &c.LogLevel)
	r.str("WAQT_LOG_FORMAT", &c.LogFormat)
	c.LogLevel, c.LogFormat = strings.ToLower(c.LogLevel), strings.ToLower(c.LogFormat)
}
