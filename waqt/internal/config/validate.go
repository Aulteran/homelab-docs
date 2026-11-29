package config

import (
	"errors"
	"fmt"
	"math"
	"net"
	"net/url"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/Aulteran/homelab-docs/waqt/internal/prayer"
)

// validate checks every rule of the configuration table and resolves the
// time zone. All problems are joined. Messages name the environment variable
// and never include secret values.
func (c *Config) validate() []error {
	var errs []error
	bad := func(name, format string, args ...any) {
		errs = append(errs, fmt.Errorf("%s: %s", name, fmt.Sprintf(format, args...)))
	}
	num := func(v float64) string { return strconv.FormatFloat(v, 'g', -1, 64) }
	rangeF := func(name string, v, lo, hi float64) {
		if !(v >= lo && v <= hi) {
			bad(name, "must be between %s and %s (got %q)", num(lo), num(hi), num(v))
		}
	}
	rangeI := func(name string, v, lo, hi int) {
		if v < lo || v > hi {
			bad(name, "must be between %d and %d (got %q)", lo, hi, strconv.Itoa(v))
		}
	}
	oneOf := func(name, v string, allowed []string) bool {
		for _, a := range allowed {
			if v == a {
				return true
			}
		}
		bad(name, "must be one of %s (got %q)", strings.Join(allowed, ", "), v)
		return false
	}

	// Location.
	if math.IsNaN(c.Latitude) {
		bad("WAQT_LATITUDE", "is required")
	} else {
		rangeF("WAQT_LATITUDE", c.Latitude, -90, 90)
	}
	if math.IsNaN(c.Longitude) {
		bad("WAQT_LONGITUDE", "is required")
	} else {
		rangeF("WAQT_LONGITUDE", c.Longitude, -180, 180)
	}
	rangeF("WAQT_ELEVATION", c.Elevation, 0, 9000)
	if c.Timezone == "" {
		bad("WAQT_TIMEZONE", "is required (an IANA name such as Asia/Riyadh)")
	} else if loc, err := time.LoadLocation(c.Timezone); err != nil {
		bad("WAQT_TIMEZONE", "unknown time zone (got %q)", c.Timezone)
	} else {
		c.loc = loc
	}
	if n := utf8.RuneCountInString(c.LocationName); n > 64 {
		bad("WAQT_LOCATION_NAME", "must be at most 64 characters (got %d)", n)
	}
	if !math.IsNaN(c.Latitude) && math.Abs(c.Latitude) > 60 && math.Abs(c.Latitude) <= 90 {
		c.Warnings = append(c.Warnings, fmt.Sprintf(
			"WAQT_LATITUDE: |latitude| %s is above 60; Fajr/Isha may be undefined or bounded by the high latitude rule, and polar dates return errors", num(c.Latitude)))
	}

	// Method.
	if oneOf("WAQT_METHOD", c.Method, prayer.MethodKeys()) {
		c.validateAngles(bad)
	}
	oneOf("WAQT_ASR", c.Asr, []string{"standard", "hanafi"})
	oneOf("WAQT_HIGH_LAT", c.HighLat, []string{"none", "middle_of_night", "one_seventh", "angle_based"})
	for _, a := range []struct {
		name string
		v    int
	}{
		{"WAQT_ADJUST_IMSAK", c.Adjust.Imsak}, {"WAQT_ADJUST_FAJR", c.Adjust.Fajr},
		{"WAQT_ADJUST_SUNRISE", c.Adjust.Sunrise}, {"WAQT_ADJUST_DHUHR", c.Adjust.Dhuhr},
		{"WAQT_ADJUST_ASR", c.Adjust.Asr}, {"WAQT_ADJUST_MAGHRIB", c.Adjust.Maghrib},
		{"WAQT_ADJUST_ISHA", c.Adjust.Isha}, {"WAQT_ADJUST_MIDNIGHT", c.Adjust.Midnight},
	} {
		rangeI(a.name, a.v, -60, 60)
	}
	rangeI("WAQT_HIJRI_OFFSET", c.HijriOffset, -2, 2)

	// Server.
	if err := checkListen(c.Listen); err != nil {
		bad("WAQT_LISTEN", "%v (got %q)", err, c.Listen)
	}
	if utf8.RuneCountInString(c.WidgetTitle) > 40 {
		bad("WAQT_WIDGET_TITLE", "must be at most 40 characters (got %d)", utf8.RuneCountInString(c.WidgetTitle))
	}

	rangeI("WAQT_API_COORD_DECIMALS", c.APICoordDecimals, 0, 6)
	if v, name := c.WidgetTitle, "WAQT_WIDGET_TITLE"; hasControl(v) {
		bad(name, "must not contain control characters")
	}
	if hasControl(c.CORSOrigin) {
		bad("WAQT_CORS_ORIGIN", "must not contain control characters")
	}

	// Calendar feed.
	rangeI("WAQT_ICS_DAYS", c.ICSDays, 1, 366)
	rangeI("WAQT_ICS_EVENT_MINUTES", c.ICSEventMinutes, 1, 120)
	errs = append(errs, prayerList("WAQT_ICS_PRAYERS", c.ICSPrayers)...)
	errs = append(errs, minuteList("WAQT_ICS_ALARM_MINUTES", c.ICSAlarmMinutes)...)

	// Notifications.
	errs = append(errs, prayerList("WAQT_NOTIFY_PRAYERS", c.NotifyPrayers)...)
	errs = append(errs, minuteList("WAQT_NOTIFY_BEFORE", c.NotifyBefore)...)
	// Secret URLs: the message must not echo the value.
	if c.NtfyURL != "" && !isHTTPURL(c.NtfyURL) {
		bad("WAQT_NTFY_URL", "must be an http or https URL")
	}
	if c.DiscordWebhookURL != "" && !isHTTPURL(c.DiscordWebhookURL) {
		bad("WAQT_DISCORD_WEBHOOK_URL", "must be an http or https URL")
	}
	if c.WebhookURL != "" && !isHTTPURL(c.WebhookURL) {
		bad("WAQT_WEBHOOK_URL", "must be an http or https URL")
	}

	c.warnToken()

	// Logging.
	oneOf("WAQT_LOG_LEVEL", c.LogLevel, []string{"debug", "info", "warn", "error"})
	oneOf("WAQT_LOG_FORMAT", c.LogFormat, []string{"text", "json"})

	return errs
}

// validateAngles checks the custom method's inputs, and rejects them for the
// built-in methods so a typo does not silently do nothing.
func (c *Config) validateAngles(bad func(string, string, ...any)) {
	if c.Method != "custom" {
		for _, s := range []struct {
			name string
			v    float64
		}{{"WAQT_FAJR_ANGLE", c.FajrAngle}, {"WAQT_ISHA_ANGLE", c.IshaAngle}, {"WAQT_ISHA_MINUTES", c.IshaMinutes}} {
			if s.v != 0 {
				bad(s.name, "is only valid with WAQT_METHOD=custom (method is %q)", c.Method)
			}
		}
		return
	}
	if c.FajrAngle == 0 {
		bad("WAQT_FAJR_ANGLE", "is required when WAQT_METHOD=custom")
	} else if !(c.FajrAngle > 0 && c.FajrAngle <= 30) {
		bad("WAQT_FAJR_ANGLE", "must be greater than 0 and at most 30 (got %q)", strconv.FormatFloat(c.FajrAngle, 'g', -1, 64))
	}
	switch {
	case c.IshaAngle != 0 && c.IshaMinutes != 0:
		bad("WAQT_ISHA_ANGLE", "set either WAQT_ISHA_ANGLE or WAQT_ISHA_MINUTES, not both")
	case c.IshaAngle == 0 && c.IshaMinutes == 0:
		bad("WAQT_ISHA_ANGLE", "WAQT_ISHA_ANGLE or WAQT_ISHA_MINUTES is required when WAQT_METHOD=custom")
	case c.IshaAngle != 0 && !(c.IshaAngle > 0 && c.IshaAngle <= 30):
		bad("WAQT_ISHA_ANGLE", "must be greater than 0 and at most 30 (got %q)", strconv.FormatFloat(c.IshaAngle, 'g', -1, 64))
	case c.IshaMinutes != 0 && !(c.IshaMinutes > 0 && c.IshaMinutes <= 180):
		bad("WAQT_ISHA_MINUTES", "must be greater than 0 and at most 180 (got %q)", strconv.FormatFloat(c.IshaMinutes, 'g', -1, 64))
	}
}

func checkListen(addr string) error {
	_, port, err := net.SplitHostPort(addr)
	if err != nil {
		return errors.New("must be host:port, for example 127.0.0.1:8080")
	}
	if n, err := strconv.Atoi(port); err != nil || n < 1 || n > 65535 {
		return errors.New("port must be a number between 1 and 65535")
	}
	return nil
}

func isHTTPURL(s string) bool {
	u, err := url.Parse(s)
	return err == nil && (u.Scheme == "http" || u.Scheme == "https") && u.Host != ""
}

func prayerList(name string, keys []string) []error {
	var errs []error
	if len(keys) == 0 {
		return []error{fmt.Errorf("%s: must list at least one prayer", name)}
	}
	seen := map[prayer.Prayer]bool{}
	for _, k := range keys {
		p, err := prayer.ParsePrayer(k)
		if err != nil {
			errs = append(errs, fmt.Errorf("%s: unknown prayer %q (use imsak, fajr, sunrise, dhuhr, asr, sunset, maghrib, isha, midnight)", name, k))
			continue
		}
		if seen[p] {
			errs = append(errs, fmt.Errorf("%s: duplicate prayer %q", name, k))
		}
		seen[p] = true
	}
	return errs
}

func minuteList(name string, mins []int) []error {
	var errs []error
	if len(mins) > 3 {
		errs = append(errs, fmt.Errorf("%s: at most 3 values allowed (got %d)", name, len(mins)))
	}
	seen := map[int]bool{}
	for _, m := range mins {
		if m < 0 || m > 120 {
			errs = append(errs, fmt.Errorf("%s: each value must be between 0 and 120 (got %q)", name, strconv.Itoa(m)))
		}
		if seen[m] {
			errs = append(errs, fmt.Errorf("%s: duplicate value %d", name, m))
		}
		seen[m] = true
	}
	return errs
}

func hasControl(s string) bool {
	for _, r := range s {
		if r < 0x20 || r == 0x7f || (r >= 0x80 && r < 0xa0) {
			return true
		}
	}
	return false
}

// minTokenLen is the length below which WAQT_ICS_TOKEN draws a warning.
const minTokenLen = 16

// warnToken adds warnings about weak or missing calendar token protection.
func (c *Config) warnToken() {
	if c.ICSToken == "" {
		if host, _, err := net.SplitHostPort(c.Listen); err == nil && !isLoopbackHost(host) {
			c.Warnings = append(c.Warnings, fmt.Sprintf(
				"WAQT_ICS_TOKEN is not set while WAQT_LISTEN (%s) is not loopback: /calendar.ics is open to anyone who can reach this address; the API is never token-protected, so restrict ingress to /calendar.ics (see README)", c.Listen))
		}
		return
	}
	if len(c.ICSToken) < minTokenLen {
		c.Warnings = append(c.Warnings, fmt.Sprintf(
			"WAQT_ICS_TOKEN is only %d characters; use at least %d (for example `openssl rand -hex 16`)", len(c.ICSToken), minTokenLen))
	}
}

func isLoopbackHost(h string) bool {
	if h == "localhost" {
		return true
	}
	ip := net.ParseIP(h)
	return ip != nil && ip.IsLoopback()
}
