package prayer

import "math"

// bounded returns Fajr and Isha (UTC hours, unadjusted) for day r on date d,
// applying the high latitude safe bounds. nextSunrise is the following day's
// sunrise, which defines the length of the night.
//
// Behaviour follows adhan: a bound is applied whenever the computed time is
// missing (NaN) or lies outside the safe window, at any latitude. With
// HighLatNone no bound is applied and a missing angle yields ErrNoTwilight.
// The Moonsighting Committee method ignores the HighLat setting and uses its
// own seasonal bounds (and, from latitude 55 up, a seventh of the night).
func bounded(loc Location, d Date, p Params, r rawDay, nextSunrise float64) (fajr, isha float64, err error) {
	night := nextSunrise - r.sunset
	fajr, isha = r.fajr, r.isha

	if p.Method.Seasonal {
		doy := d.dayOfYear()
		lat := loc.Latitude
		if lat >= 55 {
			fajr = r.sunrise - night/7
		}
		if safe := r.sunrise - seasonMorningMinutes(lat, doy, d.Year)/60; math.IsNaN(fajr) || fajr < safe {
			fajr = safe
		}
		if !p.Method.Isha.IsMinutes {
			if lat >= 55 {
				isha = r.sunset + night/7
			}
			if safe := r.sunset + seasonEveningMinutes(lat, doy, d.Year)/60; math.IsNaN(isha) || isha > safe {
				isha = safe
			}
		}
	} else {
		var fajrPortion, ishaPortion float64
		switch p.HighLat {
		case HighLatNone:
			if math.IsNaN(fajr) || (!p.Method.Isha.IsMinutes && math.IsNaN(isha)) {
				return 0, 0, ErrNoTwilight
			}
		case HighLatMiddleOfNight:
			fajrPortion, ishaPortion = 0.5, 0.5
		case HighLatOneSeventh:
			fajrPortion, ishaPortion = 1.0/7, 1.0/7
		case HighLatAngleBased:
			fajrPortion = p.Method.Fajr / 60
			ishaPortion = p.Method.Isha.Degrees / 60
			if p.Method.Isha.IsMinutes {
				ishaPortion = 0
			}
		}
		if p.HighLat != HighLatNone {
			if safe := r.sunrise - fajrPortion*night; math.IsNaN(fajr) || fajr < safe {
				fajr = safe
			}
			if !p.Method.Isha.IsMinutes {
				if safe := r.sunset + ishaPortion*night; math.IsNaN(isha) || isha > safe {
					isha = safe
				}
			}
		}
	}

	if p.Method.Isha.IsMinutes {
		// Fixed interval after sunset; adhan applies no safe bound to it.
		isha = r.sunset + p.Method.Isha.Minutes/60
	}
	return fajr, isha, nil
}
