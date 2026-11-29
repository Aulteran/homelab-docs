# Fixture generators

These scripts produce the reference data used by the accuracy tests. They are only needed
when regenerating fixtures; `go test` never runs them and never touches the network.

## Prayer times (`gen_fixtures.py`)

Reference: [adhanpy](https://pypi.org/project/adhanpy/) (a Python port of the adhan library).
The oracle version is recorded in `testdata/fixtures/prayer_times.json` under `"oracle"`.

```sh
python3 -m venv /tmp/waqt-oracle
/tmp/waqt-oracle/bin/pip install adhanpy
make fixtures          # or: /tmp/waqt-oracle/bin/python scripts/gen_fixtures.py > testdata/fixtures/prayer_times.json
```

Output is deterministic (sorted keys, 2-space indent), so regenerating with the same adhanpy
version is byte-identical. Cases cover Mecca, Toronto, London, Jakarta, Oslo and Chicago on nine
dates (equinoxes, solstices, US/EU DST transitions, a leap day), with both Asr schools and the
middle-of-night, one-seventh and angle-based high latitude rules.

adhanpy has no Tehran or Gulf method (nor Jafari midnight), so those are excluded from the
fixtures and covered by sanity tests in `internal/prayer/accuracy_test.go` instead.

## Hijri calendar (`gen_hijri_fixtures.mjs`)

Oracle: Node's built-in ICU (`Intl.DateTimeFormat('en-u-ca-islamic-civil')`, UTC), so no npm
packages or network are needed. Run it with Node 18+:

```sh
node scripts/gen_hijri_fixtures.mjs      # writes testdata/fixtures/hijri.json
```

It emits 414 Gregorian to Hijri pairs (every 79 days from 1990 to 2077 plus anchors such as
2024-03-11 = 1 Ramadan 1445). The Node and ICU versions are recorded under `"oracle"`; output is
otherwise deterministic, so regenerating with the same Node is byte-identical. `internal/hijri`
implements the tabular (arithmetic) civil calendar, which is what ICU's `islamic-civil` uses, so
the tests require exact matches. The tabular calendar can differ by one or two days from local
moon sighting; use `WAQT_HIJRI_OFFSET` to compensate.
