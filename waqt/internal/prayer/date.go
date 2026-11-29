// Package prayer computes Islamic prayer times from first principles.
//
// The engine follows the PrayTimes.org scheme (see package astro) with the
// safe-bound handling and method adjustments of the adhan family of libraries
// (MIT). The Moonsighting Committee seasonal twilight is ported from adhan-js.
package prayer

import (
	"fmt"
	"time"
)

// Date is a calendar date without a time zone.
type Date struct {
	Year  int
	Month time.Month
	Day   int
}

const (
	minYear = 1900
	maxYear = 2200
)

// ParseDate parses a strict YYYY-MM-DD date with a year in 1900..2200.
func ParseDate(s string) (Date, error) {
	if len(s) != 10 || s[4] != '-' || s[7] != '-' {
		return Date{}, fmt.Errorf("invalid date %q: want YYYY-MM-DD", s)
	}
	for i := 0; i < len(s); i++ {
		if i == 4 || i == 7 {
			continue
		}
		if s[i] < '0' || s[i] > '9' {
			return Date{}, fmt.Errorf("invalid date %q: want YYYY-MM-DD", s)
		}
	}
	num := func(a, b int) int {
		n := 0
		for _, c := range s[a:b] {
			n = n*10 + int(c-'0')
		}
		return n
	}
	y, m, d := num(0, 4), num(5, 7), num(8, 10)
	if y < minYear || y > maxYear {
		return Date{}, fmt.Errorf("invalid date %q: year must be between %d and %d", s, minYear, maxYear)
	}
	if m < 1 || m > 12 {
		return Date{}, fmt.Errorf("invalid date %q: month must be 1..12", s)
	}
	t := time.Date(y, time.Month(m), d, 0, 0, 0, 0, time.UTC)
	if d < 1 || t.Day() != d {
		return Date{}, fmt.Errorf("invalid date %q: day out of range for month", s)
	}
	return Date{Year: y, Month: time.Month(m), Day: d}, nil
}

// DateOf returns the calendar date of t in t's own location.
func DateOf(t time.Time) Date {
	y, m, d := t.Date()
	return Date{Year: y, Month: m, Day: d}
}

// AddDays returns the date n calendar days after d (n may be negative).
func (d Date) AddDays(n int) Date {
	return DateOf(time.Date(d.Year, d.Month, d.Day+n, 0, 0, 0, 0, time.UTC))
}

// String formats the date as YYYY-MM-DD.
func (d Date) String() string {
	return fmt.Sprintf("%04d-%02d-%02d", d.Year, int(d.Month), d.Day)
}

// dayOfYear returns 1..366.
func (d Date) dayOfYear() int {
	return time.Date(d.Year, d.Month, d.Day, 0, 0, 0, 0, time.UTC).YearDay()
}
