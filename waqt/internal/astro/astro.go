// Package astro holds the pure solar math used by the prayer time engine.
//
// The structure follows PrayTimes.org (Hamid Zarrabi-Zadeh); the solar position
// uses the Meeus low-order series for sub-minute accuracy (see SunPosition).
// All angles are in degrees unless stated otherwise.
package astro

import "math"

const deg2rad = math.Pi / 180

// JulianDay returns the Julian day number at 0h UT of the given Gregorian date.
func JulianDay(year int, month int, day int) float64 {
	if month <= 2 {
		year--
		month += 12
	}
	a := math.Floor(float64(year) / 100)
	b := 2 - a + math.Floor(a/4)
	return math.Floor(365.25*float64(year+4716)) + math.Floor(30.6001*float64(month+1)) + float64(day) + b - 1524.5
}

// Sun is the apparent position of the sun relevant to prayer times.
type Sun struct {
	Declination float64 // degrees
	EqTime      float64 // equation of time, hours
}

// SunPosition returns the sun's apparent declination and the equation of time
// at the given Julian day (fractional days allowed).
//
// The simple PrayTimes.org series is good to roughly 0.01 degrees, which is
// enough to shift Asr at mid latitudes by more than a minute against reference
// implementations. This function therefore uses the higher-precision low-order
// series of Meeus, Astronomical Algorithms (ch. 25, with nutation), the same
// model used by the adhan libraries. The inputs and outputs are the same as the
// PrayTimes.org SunPosition.
func SunPosition(jd float64) Sun {
	t := (jd - 2451545.0) / 36525
	l0 := FixAngle(280.4664567 + 36000.76983*t + 0.0003032*t*t)
	m := FixAngle(357.52911 + 35999.05029*t - 0.0001537*t*t)
	c := (1.914602-0.004817*t-0.000014*t*t)*Dsin(m) +
		(0.019993-0.000101*t)*Dsin(2*m) + 0.000289*Dsin(3*m)
	omega := 125.04 - 1934.136*t
	lambda := l0 + c - 0.00569 - 0.00478*Dsin(omega)
	eps0 := 23.439291 - 0.013004167*t - 0.0000001639*t*t + 0.0000005036*t*t*t
	eps := eps0 + 0.00256*Dcos(omega)

	decl := Darcsin(Dsin(eps) * Dsin(lambda))
	ra := Darctan2(Dcos(eps)*Dsin(lambda), Dcos(lambda))

	// Nutation in longitude (arcseconds converted to degrees).
	lp := FixAngle(218.3165 + 481267.8813*t)
	om := FixAngle(125.04452 - 1934.136261*t + 0.0020708*t*t)
	dpsi := (-17.2*Dsin(om) - 1.32*Dsin(2*l0) - 0.23*Dsin(2*lp) + 0.21*Dsin(2*om)) / 3600

	// Equation of time: mean longitude minus right ascension (Meeus ch. 28).
	e := l0 - 0.0057183 - ra + dpsi*Dcos(eps)
	e -= 360 * math.Round(e/360)
	return Sun{Declination: decl, EqTime: e / 15}
}

// Dsin is sine of an angle in degrees.
func Dsin(x float64) float64 { return math.Sin(x * deg2rad) }

// Dcos is cosine of an angle in degrees.
func Dcos(x float64) float64 { return math.Cos(x * deg2rad) }

// Dtan is tangent of an angle in degrees.
func Dtan(x float64) float64 { return math.Tan(x * deg2rad) }

// Darcsin returns arcsine in degrees (NaN outside [-1, 1]).
func Darcsin(x float64) float64 { return math.Asin(x) / deg2rad }

// Darccos returns arccosine in degrees (NaN outside [-1, 1]).
func Darccos(x float64) float64 { return math.Acos(x) / deg2rad }

// Darctan2 returns atan2(y, x) in degrees.
func Darctan2(y, x float64) float64 { return math.Atan2(y, x) / deg2rad }

// Darccot returns the arc cotangent of x in degrees.
func Darccot(x float64) float64 { return math.Atan2(1, x) / deg2rad }

// FixAngle wraps an angle into [0, 360).
func FixAngle(a float64) float64 { return fix(a, 360) }

// FixHour wraps an hour value into [0, 24).
func FixHour(h float64) float64 { return fix(h, 24) }

func fix(a, mode float64) float64 {
	if math.IsNaN(a) {
		return a
	}
	a -= mode * math.Floor(a/mode)
	if a < 0 {
		a += mode
	}
	return a
}
