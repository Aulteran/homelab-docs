package prayer

import (
	"fmt"
	"sort"
	"strings"
)

// Prayer identifies one of the computed times of day.
type Prayer int

// The computed times, in chronological order for a normal day.
const (
	Imsak Prayer = iota
	Fajr
	Sunrise
	Dhuhr
	Asr
	Sunset
	Maghrib
	Isha
	Midnight
)

var prayerNames = [...]string{"imsak", "fajr", "sunrise", "dhuhr", "asr", "sunset", "maghrib", "isha", "midnight"}

// String returns the lowercase key ("fajr", ...).
func (p Prayer) String() string {
	if p < 0 || int(p) >= len(prayerNames) {
		return fmt.Sprintf("prayer(%d)", int(p))
	}
	return prayerNames[p]
}

// ParsePrayer parses a lowercase prayer key (case and surrounding space tolerant).
func ParsePrayer(s string) (Prayer, error) {
	k := strings.ToLower(strings.TrimSpace(s))
	for i, n := range prayerNames {
		if n == k {
			return Prayer(i), nil
		}
	}
	return 0, fmt.Errorf("unknown prayer %q", s)
}

// Obligatory lists the five daily prayers.
var Obligatory = []Prayer{Fajr, Dhuhr, Asr, Maghrib, Isha}

// Value is either a sun depression angle in degrees or a number of minutes
// (after sunset for Isha/Maghrib, before Fajr for Imsak).
type Value struct {
	Degrees   float64
	Minutes   float64
	IsMinutes bool
}

func deg(x float64) Value  { return Value{Degrees: x} }
func mins(x float64) Value { return Value{Minutes: x, IsMinutes: true} }

// AsrSchool selects the shadow length used for Asr.
type AsrSchool int

// Asr schools.
const (
	AsrStandard AsrSchool = iota // shadow length 1 (Shafi'i, Maliki, Hanbali)
	AsrHanafi                    // shadow length 2
)

func (a AsrSchool) shadow() float64 {
	if a == AsrHanafi {
		return 2
	}
	return 1
}

// String returns "standard" or "hanafi".
func (a AsrSchool) String() string {
	if a == AsrHanafi {
		return "hanafi"
	}
	return "standard"
}

// HighLatRule selects how Fajr and Isha are bounded when twilight is
// missing or unreasonably long.
type HighLatRule int

// High latitude rules. HighLatNone applies no bound; Compute then fails with
// ErrNoTwilight when a twilight angle is never reached.
const (
	HighLatNone HighLatRule = iota
	HighLatMiddleOfNight
	HighLatOneSeventh
	HighLatAngleBased
)

// String returns the config key of the rule.
func (h HighLatRule) String() string {
	switch h {
	case HighLatNone:
		return "none"
	case HighLatMiddleOfNight:
		return "middle_of_night"
	case HighLatOneSeventh:
		return "one_seventh"
	case HighLatAngleBased:
		return "angle_based"
	}
	return fmt.Sprintf("highlat(%d)", int(h))
}

// MidnightMode selects how the middle of the night is defined.
type MidnightMode int

// Midnight modes.
const (
	MidnightStandard MidnightMode = iota // sunset to sunrise
	MidnightJafari                       // sunset to Fajr
)

// Adjustments are per-prayer offsets in minutes.
type Adjustments struct {
	Imsak, Fajr, Sunrise, Dhuhr, Asr, Maghrib, Isha, Midnight float64
}

// Method is a named set of calculation parameters.
type Method struct {
	Key, Label   string
	Fajr         float64 // Fajr depression angle in degrees
	Isha         Value
	Maghrib      Value // zero value = at sunset
	Imsak        Value // zero value = 10 minutes before Fajr
	Midnight     MidnightMode
	MethodAdjust Adjustments
	Seasonal     bool // Moonsighting Committee seasonal twilight
}

var methods = map[string]Method{
	"mwl":   {Key: "mwl", Label: "Muslim World League", Fajr: 18, Isha: deg(17), MethodAdjust: Adjustments{Dhuhr: 1}},
	"isna":  {Key: "isna", Label: "Islamic Society of North America", Fajr: 15, Isha: deg(15), MethodAdjust: Adjustments{Dhuhr: 1}},
	"egypt": {Key: "egypt", Label: "Egyptian General Authority of Survey", Fajr: 19.5, Isha: deg(17.5), MethodAdjust: Adjustments{Dhuhr: 1}},
	// Umm al-Qura: the customary +30 minutes for Isha in Ramadan is NOT applied.
	"umm_al_qura": {Key: "umm_al_qura", Label: "Umm al-Qura University, Makkah", Fajr: 18.5, Isha: mins(90)},
	"karachi":     {Key: "karachi", Label: "University of Islamic Sciences, Karachi", Fajr: 18, Isha: deg(18), MethodAdjust: Adjustments{Dhuhr: 1}},
	"tehran": {Key: "tehran", Label: "Institute of Geophysics, University of Tehran", Fajr: 17.7, Isha: deg(14),
		Maghrib: deg(4.5), Midnight: MidnightJafari},
	"dubai": {Key: "dubai", Label: "Dubai", Fajr: 18.2, Isha: deg(18.2),
		MethodAdjust: Adjustments{Sunrise: -3, Dhuhr: 3, Asr: 3, Maghrib: 3}},
	"gulf": {Key: "gulf", Label: "Gulf Region", Fajr: 19.5, Isha: mins(90)},
	"moonsighting": {Key: "moonsighting", Label: "Moonsighting Committee", Fajr: 18, Isha: deg(18), Seasonal: true,
		MethodAdjust: Adjustments{Dhuhr: 5, Maghrib: 3}},
	// custom is a placeholder: callers (config) must fill Fajr and Isha.
	"custom": {Key: "custom", Label: "Custom"},
}

// LookupMethod returns the method registered under key.
func LookupMethod(key string) (Method, bool) {
	m, ok := methods[key]
	return m, ok
}

// MethodKeys returns all method keys, sorted.
func MethodKeys() []string {
	keys := make([]string, 0, len(methods))
	for k := range methods {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	return keys
}
