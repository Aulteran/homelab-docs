// Package hijri converts between Gregorian dates and the tabular (arithmetic) Islamic civil
// calendar (Kuwaiti algorithm, epoch Friday 16 July 622 Julian, JD 1948439.5).
//
// The tabular calendar is a fixed arithmetic approximation. It can differ by one or two days
// from the observational calendar used locally, so FromGregorian accepts an offset in days.
package hijri

import (
	"fmt"
	"math"
	"time"
)

// epoch is the Julian day (at 0h UT) of 1 Muharram 1 AH in the civil calendar.
const epoch = 1948439.5

var monthNames = [12]string{
	"Muharram", "Safar", "Rabi al-Awwal", "Rabi al-Thani", "Jumada al-Awwal", "Jumada al-Thani",
	"Rajab", "Shaban", "Ramadan", "Shawwal", "Dhu al-Qadah", "Dhu al-Hijjah",
}

// Date is a Hijri calendar date. Month is 1..12.
type Date struct{ Year, Month, Day int }

// MonthName returns the English transliterated name of Hijri month m (1..12), or "" if out of range.
func MonthName(m int) string {
	if m < 1 || m > 12 {
		return ""
	}
	return monthNames[m-1]
}

// String formats the date as "1 Ramadan 1445 AH".
func (d Date) String() string {
	return fmt.Sprintf("%d %s %d AH", d.Day, MonthName(d.Month), d.Year)
}

// gregorianJD returns the Julian day at 0h UT of a proleptic Gregorian date. It normalises
// out-of-range months/days via time.Date.
func gregorianJD(y int, m time.Month, d int) float64 {
	t := time.Date(y, m, d, 0, 0, 0, 0, time.UTC)
	// Unix epoch 1970-01-01 is JD 2440587.5 at 0h UT.
	return 2440587.5 + math.Floor(float64(t.Unix())/86400)
}

// toJD returns the Julian day at 0h UT of a Hijri date.
func toJD(h Date) float64 {
	return float64(h.Day) + math.Ceil(29.5*float64(h.Month-1)) + 354*float64(h.Year-1) +
		math.Floor((3+11*float64(h.Year))/30) + epoch - 1
}

// FromGregorian converts a Gregorian date to Hijri. offsetDays shifts the Gregorian day
// before converting (for example +1 if the local moon sighting is a day ahead of the table).
func FromGregorian(y int, m time.Month, d int, offsetDays int) Date {
	jd := gregorianJD(y, m, d+offsetDays)
	jd = math.Floor(jd) + 0.5
	year := int(math.Floor((30*(jd-epoch) + 10646) / 10631))
	month := int(math.Min(12, math.Ceil((jd-(29+toJD(Date{year, 1, 1})))/29.5)+1))
	if month < 1 {
		month = 1
	}
	day := int(jd-toJD(Date{year, month, 1})) + 1
	return Date{Year: year, Month: month, Day: day}
}

// ToGregorian converts a Hijri date to its Gregorian date (no offset applied).
func ToGregorian(h Date) (int, time.Month, int) {
	jd := toJD(h)
	secs := int64(math.Round((jd - 2440587.5) * 86400))
	t := time.Unix(secs, 0).UTC()
	return t.Year(), t.Month(), t.Day()
}
