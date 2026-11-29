package astro

import (
	"math"
	"testing"
)

func TestJulianDay(t *testing.T) {
	tests := []struct {
		y, m, d int
		want    float64
	}{
		{2000, 1, 1, 2451544.5},
		{2026, 3, 20, 2461119.5},
		{1987, 1, 27, 2446822.5},
		{2028, 2, 29, 2461830.5},
	}
	for _, tc := range tests {
		if got := JulianDay(tc.y, tc.m, tc.d); math.Abs(got-tc.want) > 1e-9 {
			t.Errorf("JulianDay(%d,%d,%d) = %v, want %v", tc.y, tc.m, tc.d, got, tc.want)
		}
	}
}

func TestSunPosition(t *testing.T) {
	tests := []struct {
		name       string
		y, m, d    int
		wantDecl   float64
		declTol    float64
		eqLo, eqHi float64 // hours
	}{
		{"june solstice", 2026, 6, 21, 23.44, 0.1, -0.05, 0.05},
		{"december solstice", 2026, 12, 21, -23.44, 0.1, -0.05, 0.05},
		{"march equinox", 2026, 3, 20, 0, 0.5, -0.14, -0.10},
		{"early november (max EqT)", 2026, 11, 3, -15, 0.5, 0.2, 0.28},
		{"mid february (min EqT)", 2026, 2, 11, -14, 0.5, -0.28, -0.2},
	}
	for _, tc := range tests {
		s := SunPosition(JulianDay(tc.y, tc.m, tc.d) + 0.5)
		if math.Abs(s.Declination-tc.wantDecl) > tc.declTol {
			t.Errorf("%s: declination %v, want %v ± %v", tc.name, s.Declination, tc.wantDecl, tc.declTol)
		}
		if s.EqTime < tc.eqLo || s.EqTime > tc.eqHi {
			t.Errorf("%s: EqTime %v h outside [%v, %v]", tc.name, s.EqTime, tc.eqLo, tc.eqHi)
		}
		if math.Abs(s.EqTime) > 0.28 {
			t.Errorf("%s: EqTime %v h exceeds ±0.28", tc.name, s.EqTime)
		}
	}
}

func TestEqTimeBounded(t *testing.T) {
	for d := 0; d < 366; d++ {
		s := SunPosition(JulianDay(2026, 1, 1) + float64(d) + 0.5)
		if math.Abs(s.EqTime) > 0.28 || math.Abs(s.Declination) > 23.5 {
			t.Fatalf("day %d: out of range %+v", d, s)
		}
	}
}

func TestTrig(t *testing.T) {
	approx := func(name string, got, want float64) {
		t.Helper()
		if math.Abs(got-want) > 1e-9 {
			t.Errorf("%s = %v, want %v", name, got, want)
		}
	}
	approx("Dsin(30)", Dsin(30), 0.5)
	approx("Dcos(60)", Dcos(60), 0.5)
	approx("Dtan(45)", Dtan(45), 1)
	approx("Darcsin(.5)", Darcsin(0.5), 30)
	approx("Darccos(.5)", Darccos(0.5), 60)
	approx("Darctan2(1,1)", Darctan2(1, 1), 45)
	approx("Darccot(1)", Darccot(1), 45)
	approx("Darccot(0)", Darccot(0), 90)
	approx("FixAngle(-10)", FixAngle(-10), 350)
	approx("FixAngle(370)", FixAngle(370), 10)
	approx("FixHour(25)", FixHour(25), 1)
	approx("FixHour(-1)", FixHour(-1), 23)
	if !math.IsNaN(Darccos(1.5)) || !math.IsNaN(FixAngle(math.NaN())) {
		t.Error("expected NaN propagation")
	}
}
