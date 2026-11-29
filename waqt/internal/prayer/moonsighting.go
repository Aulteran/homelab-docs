package prayer

import "math"

// Moonsighting Committee seasonal twilight.
//
// Ported from adhan-js (https://github.com/batoulapps/adhan-js, MIT License,
// Copyright (c) Batoul Apps), which in turn implements the seasonal twilight
// formulae of the Moonsighting Committee Worldwide (Khalid Shaukat). Shafaq is
// "general".

func isLeap(y int) bool { return y%4 == 0 && (y%100 != 0 || y%400 == 0) }

// daysSinceSolstice returns the number of days since the winter solstice of
// the hemisphere (adhan convention).
func daysSinceSolstice(dayOfYear, year int, latitude float64) int {
	daysInYear := 365
	southernOffset := 172
	if isLeap(year) {
		daysInYear = 366
		southernOffset = 173
	}
	const northernOffset = 10
	if latitude >= 0 {
		d := dayOfYear + northernOffset
		if d >= daysInYear {
			d -= daysInYear
		}
		return d
	}
	d := dayOfYear - southernOffset
	if d < 0 {
		d += daysInYear
	}
	return d
}

// seasonAdjust interpolates the a,b,c,d anchors over the year.
func seasonAdjust(a, b, c, d float64, dyy int) float64 {
	x := float64(dyy)
	switch {
	case dyy < 91:
		return a + (b-a)/91*x
	case dyy < 137:
		return b + (c-b)/46*(x-91)
	case dyy < 183:
		return c + (d-c)/46*(x-137)
	case dyy < 229:
		return d + (c-d)/46*(x-183)
	case dyy < 275:
		return c + (b-c)/46*(x-229)
	}
	return b + (a-b)/91*(x-275)
}

// seasonMorningMinutes is how many minutes before sunrise Fajr falls.
func seasonMorningMinutes(lat float64, dayOfYear, year int) float64 {
	l := math.Abs(lat)
	a := 75 + 28.65/55*l
	b := 75 + 19.44/55*l
	c := 75 + 32.74/55*l
	d := 75 + 48.10/55*l
	return math.Round(seasonAdjust(a, b, c, d, daysSinceSolstice(dayOfYear, year, lat))*60) / 60
}

// seasonEveningMinutes is how many minutes after sunset Isha falls.
func seasonEveningMinutes(lat float64, dayOfYear, year int) float64 {
	l := math.Abs(lat)
	a := 75 + 25.60/55*l
	b := 75 + 2.050/55*l
	c := 75 - 9.210/55*l
	d := 75 + 6.140/55*l
	return math.Round(seasonAdjust(a, b, c, d, daysSinceSolstice(dayOfYear, year, lat))*60) / 60
}
