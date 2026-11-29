# Changelog

All notable changes to Waqt are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

## [0.1.0] - 2026-11-29

### Added
- Go module scaffold (`github.com/Aulteran/homelab-docs/waqt`, standard library only) with the `waqt` CLI
  dispatcher: `serve` (default), `times`, `check-config`, `healthcheck` and `version`. The first three
  are placeholders that exit 1 until their phases land.
- `internal/version` package carrying `Version`, `Commit` and `Date`, set at link time.
- Makefile with `build`, `test`, `race`, `vet`, `fmt`, `fmt-check`, `lint`, `cross`, `run`, `fixtures`,
  `docker` and `clean` targets. `cross` builds linux/amd64, linux/arm64 and linux/arm/v7.
- Test CI workflow (`.github/workflows/waqt-ci.yml`) running gofmt, vet, race tests and staticcheck.
- `internal/astro`: Julian day, solar declination and equation of time (Meeus low-order series, same model
  as adhan), plus degree-based trig helpers.
- `internal/prayer`: prayer time engine computing in UTC and converting with the location's time zone (DST
  safe). Methods: mwl, isna, egypt, umm_al_qura, karachi, tehran, dubai, gulf, moonsighting and a custom
  placeholder; Standard/Hanafi Asr; high latitude rules (middle of night, one seventh, angle based, none);
  Standard/Jafari midnight; per-prayer adjustments; polar days return `ErrPolar`, and `HighLatNone` returns
  `ErrNoTwilight` when a twilight angle is never reached.
- Moonsighting Committee seasonal twilight, ported from adhan-js (MIT).
- Method adjustments mirror the adhan reference (Dhuhr +1 for MWL/ISNA/Egypt/Karachi, Dubai and Moonsighting
  offsets). Umm al-Qura's Ramadan Isha +30 minutes is not applied. Asr's shadow angle uses the declination
  at 0h UT, as adhan does.
- Accuracy fixtures: `scripts/gen_fixtures.py` generates `testdata/fixtures/prayer_times.json` (360 cases, six
  cities, nine dates incl. DST days and a leap day, Umm al-Qura and all three high latitude rules) from adhanpy
  1.0.5; `TestAccuracyAgainstReference` checks every case within 1 minute (2 for |lat| > 55 and Moonsighting).
  Max observed deviation: 1 minute. Tehran and Gulf (not in adhanpy) have ordering and Isha = Maghrib + 90 min
  sanity tests. `make fixtures` uses `ORACLE_PYTHON` (default `/tmp/waqt-oracle/bin/python`).
- `internal/hijri`: tabular Islamic civil calendar (`FromGregorian` with a day offset, `ToGregorian`,
  `MonthName`, `Date.String`). `scripts/gen_hijri_fixtures.mjs` generates `testdata/fixtures/hijri.json`
  (414 dates, 1990-2077) from Node's built-in ICU `islamic-civil` calendar; tests require exact matches,
  round-trips, offsets and month names.
- `internal/config`: configuration from defaults, an optional JSON file (`WAQT_CONFIG`, unknown fields rejected)
  and `WAQT_*` environment variables (env wins). All validation problems are reported together, naming the
  variable. The `custom` method takes `WAQT_FAJR_ANGLE` plus `WAQT_ISHA_ANGLE` or `WAQT_ISHA_MINUTES`; those
  variables are rejected for any other method. Empty variables count as unset.
- Secrets (`WAQT_ICS_TOKEN`, `WAQT_NTFY_URL`, `WAQT_NTFY_TOKEN`, `WAQT_DISCORD_WEBHOOK_URL`,
  `WAQT_WEBHOOK_TOKEN`) are env or `*_FILE` only (never JSON), setting both is an error, error messages never
  echo them, and `Redacted()` shows them as `***set***`.
- `examples/waqt.example.json` (Mecca, Umm al-Qura, no secrets) and `examples/waqt.env.example`, both loaded
  by the config tests.
- `internal/schedule`: `Service` wrapping the engine with a mutex-guarded cache (at most 512 days), `Day`,
  `Range`, `Today`, `Hijri` and `TZ`, plus `Next`/`Previous` over D-1..D+2 (handles Isha after midnight and DST;
  event times are rounded to the minute; polar days are skipped unless nothing can be computed).
- `waqt times [-date YYYY-MM-DD] [-json]` prints an aligned table (or JSON) of imsak..midnight, and
  `waqt check-config` prints the redacted configuration and exits 1 on invalid configuration. Config warnings
  are logged to stderr.
- `internal/server`: JSON API (`GET /api/v1/today`, `/times?date=`, `/month?year=&month=`, `/next`), `GET /healthz`
  and optional `GET /metrics` (Prometheus text 0.0.4: build info, requests by route pattern and code, next prayer
  timestamp, notification counter). GET/HEAD only (405 otherwise), JSON errors (400/404/405/422), query strings
  bounded to 256 bytes. Middleware: panic recovery (generic 500, details logged server-side only), metrics, request
  logging (method, route pattern, status, duration; never the path or query string), `nosniff` and
  `Referrer-Policy: no-referrer` headers, and CORS on `/api/` only when `WAQT_CORS_ORIGIN` is set.
- `waqt serve` (default command) runs the server with timeouts (5 s header, 10 s read, 15 s write, 60 s idle,
  16 KiB headers) and graceful shutdown (10 s) on SIGINT/SIGTERM; `waqt healthcheck` probes `/healthz` with a
  3 s timeout and exits 0/1 (for the container HEALTHCHECK).
- `server.DayResponse` is now shared: `waqt times -json` emits the same typed document as the API, with keys in
  prayer order instead of alphabetical.
- `internal/ics`: RFC 5545 writer (CRLF, rune-safe folding at 75 octets, TEXT escaping, UTC DTSTART/DTEND, stable
  `UID`s, optional `VALARM`s, `REFRESH-INTERVAL`/`X-PUBLISHED-TTL` of 12 hours) with golden-file tests
  (`go test ./internal/ics -update` regenerates `testdata/golden/*.ics`).
- `GET /calendar.ics?days=N`: calendar feed of the configured prayers for today onward. `days` is bounded by
  `WAQT_ICS_DAYS`; when `WAQT_ICS_TOKEN` is set, `?token=` is required and compared in constant time. Tokens and
  query strings are never logged. Polar days are skipped.
- `GET /widget`: Glance extension widget (HTML fragment, no JavaScript) with the next prayer highlighted, a
  relative countdown ("in 1h 23m"), the Hijri date and the day's prayers, using Glance utility classes. Sends
  `Widget-Title` (`WAQT_WIDGET_TITLE`), `Widget-Content-Type: html` and `Cache-Control: max-age=60`; values are
  escaped by `html/template`. The Glance docs could not be fetched while building, so the header names are assumed
  from the plan. `examples/glance.yml` has the matching Glance config.
- Embedded web UI (`/`, `/app.js`, `/style.css`, `/favicon.svg` via `go:embed`): next prayer card with live
  countdown (refetches at zero and every 10 minutes), Hijri and Gregorian dates, semantic prayer table, system
  fonts, light/dark via `prefers-color-scheme` plus a persisted toggle. No CDNs, webfonts or inline scripts; `/`
  is served with a strict `'self'` Content-Security-Policy.
- `internal/notify`: ntfy (text POST, `Title`/`Tags: mosque`/`Priority` headers, optional Bearer), Discord (webhook
  JSON, honours a 429 `retry_after` once) and generic webhook (JSON event, optional Bearer) notifiers. Each send has
  a 10 s timeout and 2 retries (1 s, 3 s) on network errors and 5xx; redirects are never followed, response bodies
  are read through a size limit, and errors are scrubbed so URLs and tokens never appear in errors or logs.
- Notification scheduler: triggers for yesterday/today/tomorrow (`prayer time - before`), 90 s grace, dedupe via a
  persisted `last_fired_at` (`WAQT_STATE_FILE`, atomic temp+rename, mode 0600, written only when something fires;
  a missing or corrupt file starts fresh), sleeps at most 30 s. `serve` starts it only when a target is
  configured, on the server's shutdown context, and counts results in `waqt_notifications_total`.
- `Dockerfile`: multi-stage build (`golang:1.24-alpine` cross-compiles with `CGO_ENABLED=0`, `-trimpath`, version
  ldflags) into `gcr.io/distroless/static-debian12:nonroot` running as UID 65532. `/data` is pre-owned by that user
  so a fresh named volume is writable. The image sets `WAQT_LISTEN=0.0.0.0:8080`, `WAQT_STATE_FILE=/data/state.json`,
  and a `HEALTHCHECK` that runs `waqt healthcheck`. `.dockerignore` keeps secrets, state and fixtures out of the context.
- `docker-compose.yml`: Mecca example location, secrets loaded from an uncommitted `waqt.env` (ignored by git, created
  from `examples/waqt.env.example`), `waqt-data` volume, read-only root filesystem, `cap_drop: [ALL]`,
  `no-new-privileges`, and the port published on `127.0.0.1` only.
- `deploy/systemd/waqt.service`: runs `waqt serve` with `DynamicUser`, `StateDirectory` (`/var/lib/waqt`), an
  `EnvironmentFile` at `/etc/waqt/waqt.env`, and sandboxing (`ProtectSystem=strict`, empty capability set, native
  syscall architecture, `@system-service` filter, `AF_INET`/`AF_INET6`/`AF_UNIX` only).
- CI (`.github/workflows/waqt-ci.yml`): `test` (gofmt, vet, race tests, staticcheck), a `build` matrix for linux
  amd64/arm64/armv7, darwin arm64 and windows amd64 that uploads artifacts, and an `image` job that runs only on
  `waqt-v*` tags. It pushes `ghcr.io/aulteran/waqt` for amd64 and arm64 with `packages: write` scoped to that job.
  Top-level permissions are `contents: read`. There is no `schedule` trigger and no `pull_request_target`.
- Documentation: `README.md` (quick start for binary, Compose, Docker and systemd; configuration, API, calendar,
  notification, metrics and Glance references; accuracy and high-latitude notes; Hijri offset; FAQ), `CONTRIBUTING.md`
  (setup, gates and project rules) and `SECURITY.md` (supported versions, private reporting, scope).

### Security
- The API and `waqt times -json` round the reported latitude/longitude to `WAQT_API_COORD_DECIMALS` decimals
  (new, 0..6, default 2); the README now explains path-restricted ingress (Cloudflare Tunnel, Caddy, nginx) because
  `WAQT_ICS_TOKEN` protects only `/calendar.ics`.
- An empty `*_FILE` variable, or a secret file that is empty, is now a configuration error instead of silently
  disabling the secret. `check-config` warns about an unset `WAQT_ICS_TOKEN` on a non-loopback listen address and
  about tokens shorter than 16 characters.
- Calendar UIDs are hashed from coordinates rounded to 2 decimals, so they cannot be brute-forced back to an exact
  location (existing subscriptions get new UIDs once).
- The notifier no longer drops triggers that share a fire time (for example Sunset and Maghrib); fired keys are
  stored in the state file next to `last_fired_at`, and older state files remain valid.
- Discord messages send `allowed_mentions: {"parse": []}` so `@everyone` and role mentions never ping. The README
  documents that retries make delivery at-least-once, so a duplicate is possible.
- `WAQT_WEBHOOK_URL` is a secret: not accepted from the JSON file, and `WAQT_WEBHOOK_URL_FILE` is supported.
- `X-WR-TIMEZONE` always carries the configured zone (it showed UTC when the first day was a polar day). The UI
  CSP adds `base-uri 'none'; form-action 'none'`. `WAQT_WIDGET_TITLE` and `WAQT_CORS_ORIGIN` reject control characters.
- CI: `persist-credentials: false` on checkouts, no `latest` image tag for prerelease tags, and notes on pinning
  actions to SHAs and base images to digests.
