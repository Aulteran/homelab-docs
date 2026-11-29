// Package config loads Waqt's configuration from defaults, an optional JSON
// file (WAQT_CONFIG) and environment variables, in that order of precedence.
//
// Secrets (tokens and push/webhook URLs that act as passwords) are never read
// from the JSON file: they come from the environment, or from a file named by
// the matching *_FILE variable (Docker/Kubernetes secrets style).
package config

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"net"
	"net/url"
	"strings"
	"time"

	"github.com/Aulteran/homelab-docs/waqt/internal/prayer"
)

// redactedMark replaces secret values in Redacted().
const redactedMark = "***set***"

// ConfigFileVar names the environment variable holding the JSON file path.
const ConfigFileVar = "WAQT_CONFIG"

// Adjust holds per-prayer offsets in whole minutes (-60..60).
type Adjust struct {
	Imsak    int `json:"imsak"`
	Fajr     int `json:"fajr"`
	Sunrise  int `json:"sunrise"`
	Dhuhr    int `json:"dhuhr"`
	Asr      int `json:"asr"`
	Maghrib  int `json:"maghrib"`
	Isha     int `json:"isha"`
	Midnight int `json:"midnight"`
}

// Config is the complete, validated Waqt configuration. Fields tagged
// json:"-" are secrets and can only come from the environment or *_FILE.
type Config struct {
	Latitude     float64 `json:"latitude"`
	Longitude    float64 `json:"longitude"`
	Elevation    float64 `json:"elevation"`
	Timezone     string  `json:"timezone"`
	LocationName string  `json:"location_name"`

	Method      string  `json:"method"`
	FajrAngle   float64 `json:"fajr_angle"`   // custom method only
	IshaAngle   float64 `json:"isha_angle"`   // custom method only
	IshaMinutes float64 `json:"isha_minutes"` // custom method only
	Asr         string  `json:"asr"`
	HighLat     string  `json:"high_lat"`
	Adjust      Adjust  `json:"adjust"`
	HijriOffset int     `json:"hijri_offset"`

	Listen      string `json:"listen"`
	CORSOrigin  string `json:"cors_origin"`
	Metrics     bool   `json:"metrics"`
	WidgetTitle string `json:"widget_title"`

	// APICoordDecimals is how many decimals of latitude/longitude the API
	// reveals (0..6, default 2, about 1 km); the exact point is never exposed.
	APICoordDecimals int `json:"api_coord_decimals"`

	ICSDays         int      `json:"ics_days"`
	ICSPrayers      []string `json:"ics_prayers"`
	ICSEventMinutes int      `json:"ics_event_minutes"`
	ICSAlarmMinutes []int    `json:"ics_alarm_minutes"`

	NotifyPrayers []string `json:"notify_prayers"`
	NotifyBefore  []int    `json:"notify_before"`
	StateFile     string   `json:"state_file"`

	LogLevel  string `json:"log_level"`
	LogFormat string `json:"log_format"`

	// Secrets: env or *_FILE only.
	ICSToken          string `json:"-"`
	NtfyURL           string `json:"-"`
	NtfyToken         string `json:"-"`
	DiscordWebhookURL string `json:"-"`
	WebhookURL        string `json:"-"` // may embed credentials
	WebhookToken      string `json:"-"`

	// Warnings are non-fatal findings (for example a high latitude) for the
	// caller to log. Never part of the JSON file.
	Warnings []string `json:"-"`

	loc *time.Location // resolved by validation
}

// Default returns the configuration with every default applied. Latitude,
// longitude and timezone are required and therefore unset (NaN / empty).
func Default() Config {
	return Config{
		Latitude:         math.NaN(),
		Longitude:        math.NaN(),
		Method:           "mwl",
		Asr:              "standard",
		HighLat:          "middle_of_night",
		Listen:           "127.0.0.1:8080",
		WidgetTitle:      "Prayer Times",
		APICoordDecimals: 2,
		ICSDays:          30,
		ICSPrayers:       []string{"fajr", "dhuhr", "asr", "maghrib", "isha"},
		ICSEventMinutes:  10,
		ICSAlarmMinutes:  []int{},
		NotifyPrayers:    []string{"fajr", "dhuhr", "asr", "maghrib", "isha"},
		NotifyBefore:     []int{0},
		LogLevel:         "info",
		LogFormat:        "text",
	}
}

// Load builds a Config. lookup reads environment variables (os.LookupEnv in
// production) and readFile reads files (os.ReadFile). All problems found are
// reported together with errors.Join.
func Load(lookup func(string) (string, bool), readFile func(string) ([]byte, error)) (*Config, error) {
	c := Default()
	r := &envReader{lookup: lookup, readFile: readFile}

	if path, ok := r.get(ConfigFileVar); ok {
		if err := loadFile(&c, path, readFile); err != nil {
			return nil, fmt.Errorf("%s: %w", ConfigFileVar, err)
		}
	}
	r.apply(&c)
	errs := r.errs
	for _, e := range c.validate() {
		// A value that failed to parse is already reported; do not add a
		// misleading "is required" for the same variable.
		if name, ok := strings.CutSuffix(e.Error(), ": is required"); ok && r.reported(name) {
			continue
		}
		errs = append(errs, e)
	}
	if err := errors.Join(errs...); err != nil {
		return nil, err
	}
	return &c, nil
}

func loadFile(c *Config, path string, readFile func(string) ([]byte, error)) error {
	data, err := readFile(path)
	if err != nil {
		return fmt.Errorf("cannot read config file: %w", err)
	}
	dec := json.NewDecoder(bytes.NewReader(data))
	dec.DisallowUnknownFields()
	if err := dec.Decode(c); err != nil {
		return fmt.Errorf("invalid JSON in %s: %w", path, err)
	}
	if _, err := dec.Token(); err != io.EOF {
		return fmt.Errorf("invalid JSON in %s: unexpected data after the top-level object", path)
	}
	return nil
}

// TZ returns the configured time zone (UTC if it cannot be loaded, which
// cannot happen for a Config returned by Load).
func (c *Config) TZ() *time.Location {
	if c.loc != nil {
		return c.loc
	}
	if l, err := time.LoadLocation(c.Timezone); err == nil && c.Timezone != "" {
		return l
	}
	return time.UTC
}

// Location returns the observer location for the prayer engine.
func (c *Config) Location() prayer.Location {
	return prayer.Location{Latitude: c.Latitude, Longitude: c.Longitude, Elevation: c.Elevation, TZ: c.TZ()}
}

// Params returns the prayer engine parameters. For the custom method the
// angles come from FajrAngle and IshaAngle or IshaMinutes.
func (c *Config) Params() prayer.Params {
	m, _ := prayer.LookupMethod(c.Method)
	if c.Method == "custom" {
		m.Fajr = c.FajrAngle
		if c.IshaMinutes > 0 {
			m.Isha = prayer.Value{Minutes: c.IshaMinutes, IsMinutes: true}
		} else {
			m.Isha = prayer.Value{Degrees: c.IshaAngle}
		}
	}
	p := prayer.Params{Method: m, Adjust: prayer.Adjustments{
		Imsak: float64(c.Adjust.Imsak), Fajr: float64(c.Adjust.Fajr), Sunrise: float64(c.Adjust.Sunrise),
		Dhuhr: float64(c.Adjust.Dhuhr), Asr: float64(c.Adjust.Asr), Maghrib: float64(c.Adjust.Maghrib),
		Isha: float64(c.Adjust.Isha), Midnight: float64(c.Adjust.Midnight),
	}}
	if c.Asr == "hanafi" {
		p.Asr = prayer.AsrHanafi
	}
	switch c.HighLat {
	case "none":
		p.HighLat = prayer.HighLatNone
	case "one_seventh":
		p.HighLat = prayer.HighLatOneSeventh
	case "angle_based":
		p.HighLat = prayer.HighLatAngleBased
	default:
		p.HighLat = prayer.HighLatMiddleOfNight
	}
	return p
}

// ICSPrayerSet returns the prayers included in the calendar feed.
func (c *Config) ICSPrayerSet() []prayer.Prayer { return parsePrayers(c.ICSPrayers) }

// NotifyPrayerSet returns the prayers that trigger notifications.
func (c *Config) NotifyPrayerSet() []prayer.Prayer { return parsePrayers(c.NotifyPrayers) }

func parsePrayers(keys []string) []prayer.Prayer {
	out := make([]prayer.Prayer, 0, len(keys))
	for _, k := range keys {
		if p, err := prayer.ParsePrayer(k); err == nil {
			out = append(out, p)
		}
	}
	return out
}

// NotifyEnabled reports whether at least one notification target is configured.
func (c *Config) NotifyEnabled() bool {
	return c.NtfyURL != "" || c.DiscordWebhookURL != "" || c.WebhookURL != ""
}

// ICSTokenRequired reports whether /calendar.ics demands a token.
func (c *Config) ICSTokenRequired() bool { return c.ICSToken != "" }

// ListenPort returns the port part of Listen (empty if Listen is malformed).
func (c *Config) ListenPort() string {
	_, port, err := net.SplitHostPort(c.Listen)
	if err != nil {
		return ""
	}
	return port
}

// Redacted returns a printable view of the configuration (for check-config).
// Secret values are replaced by "***set***" (or "" when unset); the generic
// webhook URL is reduced to scheme and host because it may embed credentials.
func (c *Config) Redacted() map[string]any {
	secret := func(v string) string {
		if v == "" {
			return ""
		}
		return redactedMark
	}
	webhook := ""
	if c.WebhookURL != "" {
		webhook = redactedMark
		if u, err := url.Parse(c.WebhookURL); err == nil && u.Host != "" {
			webhook = u.Scheme + "://" + u.Host
		}
	}
	return map[string]any{
		"latitude":            c.Latitude,
		"longitude":           c.Longitude,
		"elevation":           c.Elevation,
		"timezone":            c.Timezone,
		"location_name":       c.LocationName,
		"method":              c.Method,
		"fajr_angle":          c.FajrAngle,
		"isha_angle":          c.IshaAngle,
		"isha_minutes":        c.IshaMinutes,
		"asr":                 c.Asr,
		"high_lat":            c.HighLat,
		"adjust":              c.Adjust,
		"hijri_offset":        c.HijriOffset,
		"listen":              c.Listen,
		"cors_origin":         c.CORSOrigin,
		"metrics":             c.Metrics,
		"widget_title":        c.WidgetTitle,
		"api_coord_decimals":  c.APICoordDecimals,
		"ics_days":            c.ICSDays,
		"ics_prayers":         append([]string(nil), c.ICSPrayers...),
		"ics_event_minutes":   c.ICSEventMinutes,
		"ics_alarm_minutes":   append([]int(nil), c.ICSAlarmMinutes...),
		"ics_token":           secret(c.ICSToken),
		"notify_enabled":      c.NotifyEnabled(),
		"notify_prayers":      append([]string(nil), c.NotifyPrayers...),
		"notify_before":       append([]int(nil), c.NotifyBefore...),
		"ntfy_url":            secret(c.NtfyURL),
		"ntfy_token":          secret(c.NtfyToken),
		"discord_webhook_url": secret(c.DiscordWebhookURL),
		"webhook_url":         webhook,
		"webhook_token":       secret(c.WebhookToken),
		"state_file":          c.StateFile,
		"log_level":           c.LogLevel,
		"log_format":          c.LogFormat,
	}
}
