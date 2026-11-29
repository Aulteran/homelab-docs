package prayer

import (
	"errors"
	"fmt"
	"math"
	"time"

	"github.com/Aulteran/homelab-docs/waqt/internal/astro"
)

// ErrPolar is returned when the sun does not rise or set on the requested date.
var ErrPolar = errors.New("sun does not rise or set on this date at this latitude")

// ErrNoTwilight is returned with HighLatNone when the Fajr or Isha twilight
// angle is never reached on the requested date. Choose a high latitude rule
// to get bounded times instead.
var ErrNoTwilight = errors.New("twilight angle is not reached on this date and no high latitude rule is set")

// Params bundles the user-selectable calculation settings.
type Params struct {
	Method  Method
	Asr     AsrSchool
	HighLat HighLatRule
	Adjust  Adjustments
}

// Location is an observer position and the zone times are expressed in.
type Location struct {
	Latitude, Longitude, Elevation float64
	TZ                             *time.Location
}

// Times holds one day of prayer times at full precision (callers round).
// Isha and Midnight may fall on the next calendar day.
type Times struct {
	Date                                                              Date
	Imsak, Fajr, Sunrise, Dhuhr, Asr, Sunset, Maghrib, Isha, Midnight time.Time
}

// Get returns the time for p (zero time for an unknown prayer).
func (t Times) Get(p Prayer) time.Time {
	switch p {
	case Imsak:
		return t.Imsak
	case Fajr:
		return t.Fajr
	case Sunrise:
		return t.Sunrise
	case Dhuhr:
		return t.Dhuhr
	case Asr:
		return t.Asr
	case Sunset:
		return t.Sunset
	case Maghrib:
		return t.Maghrib
	case Isha:
		return t.Isha
	case Midnight:
		return t.Midnight
	}
	return time.Time{}
}

// RoundMinute rounds t to the nearest minute, ties rounding up.
func RoundMinute(t time.Time) time.Time {
	return t.Add(30 * time.Second).Truncate(time.Minute)
}

// rawDay holds one day's solar events as hours UTC since 0h UT of the date
// (unwrapped, so they may be negative or exceed 24). NaN marks "never happens".
type rawDay struct {
	dhuhr, sunrise, sunset, asr float64
	fajr, isha                  float64 // angle-based; NaN if the angle is not reached
	maghribAngle                float64 // NaN unless the method uses a Maghrib angle
	imsakAngle                  float64 // NaN unless the method uses an Imsak angle
}

// solver evaluates sun events for one date and place.
type solver struct {
	jd0      float64 // JD at 0h UT of the date
	lat, lng float64
}

func (s solver) sun(h float64) astro.Sun { return astro.SunPosition(s.jd0 + h/24) }

func (s solver) noon(h float64) float64 { return 12 - s.lng/15 - s.sun(h).EqTime }

// angleTime returns the UTC hour at which the sun is depression degrees below
// the horizon (negative = above), before or after solar noon. Iterated so the
// sun position is evaluated at the event time itself.
func (s solver) angleTime(depression float64, after bool) float64 {
	guess := s.noon(12 - s.lng/15)
	if after {
		guess += 6
	} else {
		guess -= 6
	}
	v := guess
	for i := 0; i < 4; i++ {
		sun := s.sun(v)
		cosH := (-astro.Dsin(depression) - astro.Dsin(s.lat)*astro.Dsin(sun.Declination)) /
			(astro.Dcos(s.lat) * astro.Dcos(sun.Declination))
		t := astro.Darccos(cosH) / 15
		if math.IsNaN(t) {
			return math.NaN()
		}
		noon := s.noon(v)
		if after {
			v = noon + t
		} else {
			v = noon - t
		}
	}
	return v
}

// asrTime returns the UTC hour of Asr for the given shadow factor.
//
// The shadow angle is derived from the sun's declination at 0h UT of the date,
// as the adhan libraries do (the hour angle itself still uses the declination
// at the event time). Using the declination at Asr time instead moves Asr by up
// to ~2 minutes around the equinoxes, so this mirrors the reference to keep
// results interchangeable with widely used apps.
func (s solver) asrTime(shadow float64) float64 {
	decl0 := s.sun(0).Declination
	angle := -astro.Darccot(shadow + astro.Dtan(math.Abs(s.lat-decl0)))
	v := s.noon(12-s.lng/15) + 3.5
	for i := 0; i < 4; i++ {
		sun := s.sun(v)
		cosH := (-astro.Dsin(angle) - astro.Dsin(s.lat)*astro.Dsin(sun.Declination)) /
			(astro.Dcos(s.lat) * astro.Dcos(sun.Declination))
		t := astro.Darccos(cosH) / 15
		if math.IsNaN(t) {
			return math.NaN()
		}
		v = s.noon(v) + t
	}
	return v
}

func solveDay(loc Location, d Date, p Params) rawDay {
	s := solver{
		jd0: astro.JulianDay(d.Year, int(d.Month), d.Day),
		lat: loc.Latitude,
		lng: loc.Longitude,
	}
	horizon := 0.833 + 0.0347*math.Sqrt(math.Max(loc.Elevation, 0))
	r := rawDay{
		dhuhr:        s.noon(12 - s.lng/15),
		sunrise:      s.angleTime(horizon, false),
		sunset:       s.angleTime(horizon, true),
		asr:          s.asrTime(p.Asr.shadow()),
		fajr:         s.angleTime(p.Method.Fajr, false),
		isha:         math.NaN(),
		maghribAngle: math.NaN(),
		imsakAngle:   math.NaN(),
	}
	// Refine Dhuhr with the sun position at noon itself.
	r.dhuhr = s.noon(r.dhuhr)
	if !p.Method.Isha.IsMinutes {
		r.isha = s.angleTime(p.Method.Isha.Degrees, true)
	}
	if !p.Method.Maghrib.IsMinutes && p.Method.Maghrib.Degrees > 0 {
		r.maghribAngle = s.angleTime(p.Method.Maghrib.Degrees, true)
	}
	if !p.Method.Imsak.IsMinutes && p.Method.Imsak.Degrees > 0 {
		r.imsakAngle = s.angleTime(p.Method.Imsak.Degrees, false)
	}
	return r
}

func validate(loc Location, p Params) error {
	if math.IsNaN(loc.Latitude) || loc.Latitude < -90 || loc.Latitude > 90 {
		return fmt.Errorf("latitude %v out of range", loc.Latitude)
	}
	if math.IsNaN(loc.Longitude) || loc.Longitude < -180 || loc.Longitude > 180 {
		return fmt.Errorf("longitude %v out of range", loc.Longitude)
	}
	if loc.TZ == nil {
		return errors.New("location has no time zone")
	}
	if p.Method.Fajr <= 0 {
		return fmt.Errorf("method %q has no Fajr angle", p.Method.Key)
	}
	if p.Method.Isha.IsMinutes {
		if p.Method.Isha.Minutes <= 0 {
			return fmt.Errorf("method %q has no Isha interval", p.Method.Key)
		}
	} else if p.Method.Isha.Degrees <= 0 {
		return fmt.Errorf("method %q has no Isha angle", p.Method.Key)
	}
	return nil
}

// Compute returns the prayer times for date d at loc, at full precision.
// Dates are civil dates in loc.TZ; all events are computed in UTC and converted,
// so DST needs no special handling.
func Compute(loc Location, d Date, p Params) (Times, error) {
	if err := validate(loc, p); err != nil {
		return Times{}, err
	}
	r0 := solveDay(loc, d, p)
	d1 := d.AddDays(1)
	r1 := solveDay(loc, d1, p)
	if math.IsNaN(r0.sunrise) || math.IsNaN(r0.sunset) || math.IsNaN(r1.sunrise) || math.IsNaN(r0.asr) {
		return Times{}, ErrPolar
	}

	// r1 is relative to the next day's 0h UT, hence the +24 below.
	nextSunrise := r1.sunrise + 24
	fajr, isha, err := bounded(loc, d, p, r0, nextSunrise)
	if err != nil {
		return Times{}, err
	}

	// Maghrib: sunset, sunset + minutes, or an angle (never before sunset).
	maghrib := r0.sunset
	switch {
	case p.Method.Maghrib.IsMinutes:
		maghrib += p.Method.Maghrib.Minutes / 60
	case !math.IsNaN(r0.maghribAngle):
		maghrib = math.Max(r0.maghribAngle, r0.sunset)
	}

	// Imsak.
	imsak := fajr - 10.0/60
	switch {
	case p.Method.Imsak.IsMinutes:
		imsak = fajr - p.Method.Imsak.Minutes/60
	case !math.IsNaN(r0.imsakAngle):
		imsak = r0.imsakAngle
	}

	// Midnight.
	endOfNight := nextSunrise
	if p.Method.Midnight == MidnightJafari {
		r2 := solveDay(loc, d.AddDays(2), p)
		nextFajr, _, err := bounded(loc, d1, p, r1, r2.sunrise+24)
		if err != nil {
			return Times{}, err
		}
		endOfNight = nextFajr + 24
	}
	midnight := r0.sunset + (endOfNight-r0.sunset)/2

	ma, ua := p.Method.MethodAdjust, p.Adjust
	base := time.Date(d.Year, d.Month, d.Day, 0, 0, 0, 0, time.UTC)
	at := func(h, adjMinutes float64) time.Time {
		h += adjMinutes / 60
		return base.Add(time.Duration(math.Round(h * float64(time.Hour)))).In(loc.TZ)
	}
	return Times{
		Date:     d,
		Imsak:    at(imsak, ma.Imsak+ua.Imsak),
		Fajr:     at(fajr, ma.Fajr+ua.Fajr),
		Sunrise:  at(r0.sunrise, ma.Sunrise+ua.Sunrise),
		Dhuhr:    at(r0.dhuhr, ma.Dhuhr+ua.Dhuhr),
		Asr:      at(r0.asr, ma.Asr+ua.Asr),
		Sunset:   at(r0.sunset, 0),
		Maghrib:  at(maghrib, ma.Maghrib+ua.Maghrib),
		Isha:     at(isha, ma.Isha+ua.Isha),
		Midnight: at(midnight, ma.Midnight+ua.Midnight),
	}, nil
}
