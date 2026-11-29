package main

import (
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"sort"
	"strings"
	"text/tabwriter"
	"time"

	"github.com/Aulteran/homelab-docs/waqt/internal/config"
	"github.com/Aulteran/homelab-docs/waqt/internal/hijri"
	"github.com/Aulteran/homelab-docs/waqt/internal/prayer"
	"github.com/Aulteran/homelab-docs/waqt/internal/schedule"
)

// loadConfig reads the configuration from the process environment and logs
// any non-fatal warnings to stderr.
func loadConfig(stderr io.Writer) (*config.Config, error) {
	cfg, err := config.Load(os.LookupEnv, os.ReadFile)
	if err != nil {
		return nil, err
	}
	for _, w := range cfg.Warnings {
		fmt.Fprintf(stderr, "waqt: warning: %s\n", w)
	}
	return cfg, nil
}

func newService(cfg *config.Config) *schedule.Service {
	return schedule.New(cfg.Location(), cfg.Params(), cfg.HijriOffset)
}

var allPrayers = []prayer.Prayer{
	prayer.Imsak, prayer.Fajr, prayer.Sunrise, prayer.Dhuhr, prayer.Asr,
	prayer.Sunset, prayer.Maghrib, prayer.Isha, prayer.Midnight,
}

func titleCase(s string) string {
	if s == "" {
		return s
	}
	return strings.ToUpper(s[:1]) + s[1:]
}

// timesCmd prints one day of prayer times as a table or JSON.
func timesCmd(args []string, stdout, stderr io.Writer) int {
	fs := flag.NewFlagSet("waqt times", flag.ContinueOnError)
	fs.SetOutput(stderr)
	dateFlag := fs.String("date", "", "date as YYYY-MM-DD (default: today in the configured time zone)")
	asJSON := fs.Bool("json", false, "print JSON instead of a table")
	if err := fs.Parse(args); err != nil {
		if errors.Is(err, flag.ErrHelp) {
			return exitOK
		}
		return exitUsage
	}
	if fs.NArg() > 0 {
		fmt.Fprintf(stderr, "waqt times: unexpected argument %q\n", fs.Arg(0))
		return exitUsage
	}

	var date prayer.Date
	if *dateFlag != "" {
		d, err := prayer.ParseDate(*dateFlag)
		if err != nil {
			fmt.Fprintf(stderr, "waqt times: -date: %v\n", err)
			return exitUsage
		}
		date = d
	}

	cfg, err := loadConfig(stderr)
	if err != nil {
		fmt.Fprintf(stderr, "waqt: invalid configuration:\n%v\n", err)
		return exitError
	}
	svc := newService(cfg)
	if *dateFlag == "" {
		date = prayer.DateOf(time.Now().In(svc.TZ()))
	}
	day, err := svc.Day(date)
	if err != nil {
		fmt.Fprintf(stderr, "waqt times: %s: %v\n", date, err)
		return exitError
	}
	h := svc.Hijri(date)

	if *asJSON {
		timings := make(map[string]string, len(allPrayers))
		for _, p := range allPrayers {
			timings[p.String()] = prayer.RoundMinute(day.Get(p)).Format(time.RFC3339)
		}
		out := map[string]any{
			"date": date.String(),
			"hijri": map[string]any{
				"day": h.Day, "month": h.Month, "month_name": monthName(h.Month),
				"year": h.Year, "formatted": h.String(),
			},
			"location": map[string]any{
				"name": cfg.LocationName, "latitude": cfg.Latitude,
				"longitude": cfg.Longitude, "timezone": cfg.Timezone,
			},
			"method":  cfg.Method,
			"asr":     cfg.Asr,
			"timings": timings,
		}
		enc := json.NewEncoder(stdout)
		enc.SetIndent("", "  ")
		if err := enc.Encode(out); err != nil {
			fmt.Fprintf(stderr, "waqt times: %v\n", err)
			return exitError
		}
		return exitOK
	}

	name := cfg.LocationName
	if name == "" {
		name = fmt.Sprintf("%.4f, %.4f", cfg.Latitude, cfg.Longitude)
	}
	fmt.Fprintf(stdout, "%s  (%s)\n", name, cfg.Timezone)
	fmt.Fprintf(stdout, "%s  %s  method=%s asr=%s\n\n", date, h, cfg.Method, cfg.Asr)
	tw := tabwriter.NewWriter(stdout, 0, 0, 2, ' ', 0)
	for _, p := range allPrayers {
		t := prayer.RoundMinute(day.Get(p))
		suffix := ""
		if prayer.DateOf(t) != date {
			suffix = " (+1 day)"
		}
		fmt.Fprintf(tw, "%s\t%s%s\n", titleCase(p.String()), t.Format("15:04"), suffix)
	}
	if err := tw.Flush(); err != nil {
		return exitError
	}
	return exitOK
}

func monthName(m int) string { return hijri.MonthName(m) }

// checkConfigCmd validates the configuration and prints it with secrets
// redacted. It exits 1 when the configuration is invalid.
func checkConfigCmd(args []string, stdout, stderr io.Writer) int {
	if code, ok := noArgs("check-config", args, stderr); !ok {
		return code
	}
	cfg, err := loadConfig(stderr)
	if err != nil {
		fmt.Fprintf(stderr, "waqt: invalid configuration:\n%v\n", err)
		return exitError
	}
	red := cfg.Redacted()
	keys := make([]string, 0, len(red))
	for k := range red {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	tw := tabwriter.NewWriter(stdout, 0, 0, 2, ' ', 0)
	for _, k := range keys {
		fmt.Fprintf(tw, "%s\t%v\n", k, red[k])
	}
	if err := tw.Flush(); err != nil {
		return exitError
	}
	fmt.Fprintln(stdout, "\nconfiguration OK")
	return exitOK
}
