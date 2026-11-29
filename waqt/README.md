# Waqt

[![waqt-ci](https://github.com/Aulteran/homelab-docs/actions/workflows/waqt-ci.yml/badge.svg)](https://github.com/Aulteran/homelab-docs/actions/workflows/waqt-ci.yml)
![Go 1.24](https://img.shields.io/badge/go-1.24-00ADD8?logo=go)
![License: MIT](https://img.shields.io/badge/license-MIT-blue)
![Image: ghcr.io/aulteran/waqt](https://img.shields.io/badge/image-ghcr.io%2Faulteran%2Fwaqt-2496ED?logo=docker)

Waqt (وقت, "time") is a self-hosted, privacy-first Islamic prayer times server for homelabs. It ships as a
single static Go binary that does all calculation locally, and serves a JSON API, an iCalendar feed, a Glance
widget, a small web page, Prometheus metrics and optional push notifications.

<!-- Screenshot: add a capture of the web UI here once one is available. -->

This project lives in the [`Aulteran/homelab-docs`](https://github.com/Aulteran/homelab-docs) monorepo under
`waqt/`. Every path in this README is relative to that `waqt/` directory unless it starts with `../`.

## Features

- **Local calculation.** Prayer times are computed inside the binary using standard solar math. No external API is called.
- **Accurate to the reference.** Checked against the adhanpy 1.0.5 library across 360 fixture cases (see [Accuracy](#accuracy)).
- **Methods.** `mwl`, `isna`, `egypt`, `umm_al_qura`, `karachi`, `tehran`, `dubai`, `gulf`, `moonsighting`, and `custom`.
- **JSON API** for today, a single day, a month, and the next prayer.
- **iCalendar feed** (`/calendar.ics`) with optional token protection and alarms.
- **Glance widget** (`/widget`) and an embedded web page (`/`) with a live countdown, light and dark themes, and no CDNs.
- **Notifications** to [ntfy](https://ntfy.sh), Discord, or a generic JSON webhook, with restart-safe de-duplication.
- **Prometheus metrics** (`/metrics`), off by default.
- **Single static binary**, standard library only, cross-compiled for linux/amd64, linux/arm64 and linux/arm/v7, plus a distroless container image.

## Privacy

- Calculation never leaves the host. Waqt makes no outbound calls to compute times, and the web page loads nothing from third-party origins.
- Only the notifier makes outbound HTTP requests, and only to the targets you configure.
- Logs record the method, route pattern, status and duration. They never contain query strings, secret values or notification URLs.
- Secrets (calendar token, ntfy topic URL and token, Discord webhook, webhook URL and token) come only from environment variables or `*_FILE` paths, never from the JSON file. `waqt check-config` prints them as `***set***`. A `*_FILE` variable that is set but empty, or points to an empty file, is an error rather than silently disabling the secret.
- The API rounds the location it reports to `WAQT_API_COORD_DECIMALS` decimals (default 2, about 1 km), and calendar UIDs are derived from the same rounded value, so neither reveals an exact home position. `waqt times -json` uses the same rounding.
- `WAQT_ICS_TOKEN` protects only `/calendar.ics`. If you expose Waqt publicly, restrict the ingress to that path (see [Exposing the calendar safely](#exposing-the-calendar-safely)).

## Quick start

Pick one. All examples use the neutral Mecca example location.

### Binary

```sh
cd waqt
make build                 # writes bin/waqt
export WAQT_LATITUDE=21.4225 WAQT_LONGITUDE=39.8262 WAQT_TIMEZONE=Asia/Riyadh \
       WAQT_LOCATION_NAME=Mecca WAQT_METHOD=umm_al_qura
./bin/waqt times           # print today
./bin/waqt serve           # listens on 127.0.0.1:8080 by default
```

### Docker Compose

```sh
cd waqt
cp examples/waqt.env.example waqt.env    # optional: add secrets here (git-ignored)
docker compose up -d --build
curl -s http://127.0.0.1:8080/healthz
```

The compose file publishes the port on `127.0.0.1` only. Put a reverse proxy or tunnel in front of it if other
machines need it.

### Docker run

```sh
docker run -d --name waqt -p 127.0.0.1:8080:8080 \
  -e WAQT_LATITUDE=21.4225 -e WAQT_LONGITUDE=39.8262 \
  -e WAQT_TIMEZONE=Asia/Riyadh -e WAQT_METHOD=umm_al_qura \
  -v waqt-data:/data \
  ghcr.io/aulteran/waqt:latest
```

The image runs as UID 65532 (distroless `nonroot`). `/data` is pre-owned by that user, so a fresh named volume is
writable. For a bind mount, `chown 65532:65532` the host directory first. The image is published on `waqt-v*` tags;
otherwise build it locally with `docker build -t waqt .` from `waqt/`.

### systemd (for example in an LXC container)

`deploy/systemd/waqt.service` runs `waqt serve` as a dynamic, unprivileged user with a `StateDirectory`
(`/var/lib/waqt`) and a sandbox (`ProtectSystem=strict`, empty capability set, a restricted syscall filter and only
IPv4, IPv6 and Unix sockets).

```sh
install -m 0755 bin/waqt /usr/local/bin/waqt
install -D -m 0600 waqt.env /etc/waqt/waqt.env      # from examples/waqt.env.example
install -m 0644 deploy/systemd/waqt.service /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now waqt
```

## Subcommands

| Command | Purpose |
| --- | --- |
| `waqt serve` | Run the HTTP server and notifier (the default when no command is given). Stops on SIGINT or SIGTERM with a 10 s grace period. |
| `waqt times [-date YYYY-MM-DD] [-json]` | Print one day (default: today in `WAQT_TIMEZONE`) as a table, or as the same JSON document the API returns. |
| `waqt check-config` | Validate configuration, print it with secrets redacted, exit 1 if invalid. |
| `waqt healthcheck` | Probe `/healthz` with a 3 s timeout and exit 0 or 1. Used by the container `HEALTHCHECK`. |
| `waqt version` | Print version, commit, build date and Go version. |

Only `times` takes flags. Unknown commands exit with status 2.

Example output for the Mecca location, real output from `waqt times`:

```text
$ waqt times -date 2026-03-20
Mecca  (Asia/Riyadh)
2026-03-20  1 Shawwal 1447 AH  method=umm_al_qura asr=standard

Imsak     04:59
Fajr      05:09
Sunrise   06:25
Dhuhr     12:28
Asr       15:53
Sunset    18:32
Maghrib   18:32
Isha      20:02
Midnight  00:28 (+1 day)
```

## Configuration

Settings come from three layers, lowest precedence first:

1. Built-in defaults.
2. An optional JSON file named by `WAQT_CONFIG` (see [`examples/waqt.example.json`](examples/waqt.example.json)). Unknown fields are rejected.
3. `WAQT_*` environment variables. An environment variable always wins over the file.

Empty environment variables count as unset. All validation problems are reported together, each naming its variable.
Secrets are never read from the JSON file. The reference file is [`examples/waqt.env.example`](examples/waqt.env.example).

### Location and calculation

| Variable | Default | Rule |
| --- | --- | --- |
| `WAQT_LATITUDE` | required | -90 to 90 |
| `WAQT_LONGITUDE` | required | -180 to 180 |
| `WAQT_ELEVATION` | `0` | metres, 0 to 9000 |
| `WAQT_TIMEZONE` | required | IANA name, for example `Asia/Riyadh` (tzdata is embedded) |
| `WAQT_LOCATION_NAME` | empty | at most 64 characters |
| `WAQT_METHOD` | `mwl` | `mwl`, `isna`, `egypt`, `umm_al_qura`, `karachi`, `tehran`, `dubai`, `gulf`, `moonsighting`, `custom` |
| `WAQT_FAJR_ANGLE` | none | `custom` only; greater than 0 and at most 30 |
| `WAQT_ISHA_ANGLE` | none | `custom` only; greater than 0 and at most 30. Set this or `WAQT_ISHA_MINUTES`, not both |
| `WAQT_ISHA_MINUTES` | none | `custom` only; greater than 0 and at most 180 |
| `WAQT_ASR` | `standard` | `standard` or `hanafi` |
| `WAQT_HIGH_LAT` | `middle_of_night` | `none`, `middle_of_night`, `one_seventh`, `angle_based` |
| `WAQT_ADJUST_IMSAK`, `_FAJR`, `_SUNRISE`, `_DHUHR`, `_ASR`, `_MAGHRIB`, `_ISHA`, `_MIDNIGHT` | `0` | whole minutes, -60 to 60 |
| `WAQT_HIJRI_OFFSET` | `0` | days, -2 to 2 (see [Hijri dates](#hijri-dates)) |

The angle and minute variables are rejected for any method other than `custom`, so a typo cannot silently do nothing.

### Server

| Variable | Default | Rule |
| --- | --- | --- |
| `WAQT_LISTEN` | `127.0.0.1:8080` | `host:port`. The container image sets `0.0.0.0:8080` |
| `WAQT_CORS_ORIGIN` | empty | empty sends no CORS header. Any value, including `*`, applies to `/api/*` only. No control characters |
| `WAQT_METRICS` | `false` | `true` enables `/metrics` |
| `WAQT_WIDGET_TITLE` | `Prayer Times` | at most 40 characters, no control characters |
| `WAQT_API_COORD_DECIMALS` | `2` | 0 to 6. Decimals of latitude and longitude shown by the API (2 is about 1 km, 0 about 100 km). The calculation always uses the exact values |
| `WAQT_LOG_LEVEL` | `info` | `debug`, `info`, `warn`, `error` |
| `WAQT_LOG_FORMAT` | `text` | `text` or `json` |

### Calendar feed

| Variable | Default | Rule |
| --- | --- | --- |
| `WAQT_ICS_DAYS` | `30` | 1 to 366. Upper bound for the `days` query parameter |
| `WAQT_ICS_PRAYERS` | `fajr,dhuhr,asr,maghrib,isha` | comma-separated list of any of `imsak`, `fajr`, `sunrise`, `dhuhr`, `asr`, `sunset`, `maghrib`, `isha`, `midnight`; no duplicates |
| `WAQT_ICS_EVENT_MINUTES` | `10` | 1 to 120 |
| `WAQT_ICS_ALARM_MINUTES` | empty | up to 3 values, each 0 to 120 minutes before the event |
| `WAQT_ICS_TOKEN`, `WAQT_ICS_TOKEN_FILE` | empty | **secret**. When set, `?token=` is required. Use at least 16 random characters (for example `openssl rand -hex 16`); `check-config` warns about shorter tokens, and about an unset token when `WAQT_LISTEN` is not loopback. Protects `/calendar.ics` only, not `/api/v1/*` |

### Notifications

Notifications are enabled exactly when at least one target is configured.

| Variable | Default | Rule |
| --- | --- | --- |
| `WAQT_NOTIFY_PRAYERS` | `fajr,dhuhr,asr,maghrib,isha` | same list rules as `WAQT_ICS_PRAYERS` |
| `WAQT_NOTIFY_BEFORE` | `0` | up to 3 values, each 0 to 120 minutes before; `0` means at prayer time |
| `WAQT_NTFY_URL`, `WAQT_NTFY_URL_FILE` | empty | **secret**. The topic URL works like a password. http or https |
| `WAQT_NTFY_TOKEN`, `WAQT_NTFY_TOKEN_FILE` | empty | **secret**. Sent as a Bearer token |
| `WAQT_DISCORD_WEBHOOK_URL`, `WAQT_DISCORD_WEBHOOK_URL_FILE` | empty | **secret**. http or https |
| `WAQT_WEBHOOK_URL`, `WAQT_WEBHOOK_URL_FILE` | empty | **secret** (it may embed credentials). http or https. Environment or `*_FILE` only, not the JSON file. `check-config` shows only its scheme and host |
| `WAQT_WEBHOOK_TOKEN`, `WAQT_WEBHOOK_TOKEN_FILE` | empty | **secret**. Sent as a Bearer token |
| `WAQT_STATE_FILE` | empty | path for the de-duplication state. Empty means in-memory only, so a restart can repeat a notification |

Setting both a variable and its `_FILE` form is an error. `_FILE` values have surrounding whitespace trimmed.

### Environment variables in the container image

The image sets `WAQT_LISTEN=0.0.0.0:8080` and `WAQT_STATE_FILE=/data/state.json`. Set the location and any other
variables with `-e` flags, or pass them through `waqt.env` as the compose example does.

## API reference

Only `GET` and `HEAD` are accepted (anything else returns 405). Errors are JSON, `{"error":"..."}`, with status 400
(bad parameters), 401 (calendar token), 404, 405, or 422 (the sun does not rise or set, or twilight is never reached
at that latitude). On the API and calendar routes, query strings longer than 256 bytes return 400. Times are RFC 3339 and rounded to the minute.

| Route | Response |
| --- | --- |
| `GET /api/v1/today` | Day document for today in `WAQT_TIMEZONE`. `Cache-Control: no-cache` |
| `GET /api/v1/times?date=YYYY-MM-DD` | Day document. Missing or invalid date returns 400 |
| `GET /api/v1/month?year=YYYY&month=M` | `{"year","month","days":[...]}`. Year 1900 to 2200, month 1 to 12 |
| `GET /api/v1/next` | `{"prayer","time","seconds_remaining","previous":{"prayer","time"}}`. After Isha this is tomorrow's Fajr. Sunrise is never "next" |
| `GET /calendar.ics?days=N&token=T` | iCalendar feed. `days` is at most `WAQT_ICS_DAYS` |
| `GET /widget` | Glance widget HTML fragment (see [Glance](#glance-widget)) |
| `GET /` | Web page. Also `/app.js`, `/style.css`, `/favicon.svg` |
| `GET /healthz` | `{"status":"ok","version":"..."}` |
| `GET /metrics` | Prometheus text format 0.0.4. Only when `WAQT_METRICS=true`; otherwise 404 |

Examples against the Mecca location:

```sh
curl -s http://127.0.0.1:8080/api/v1/today
curl -s 'http://127.0.0.1:8080/api/v1/times?date=2026-03-20'
curl -s 'http://127.0.0.1:8080/api/v1/month?year=2026&month=3'
curl -s http://127.0.0.1:8080/api/v1/next
curl -s 'http://127.0.0.1:8080/calendar.ics?days=7&token=YOUR_TOKEN'
curl -s http://127.0.0.1:8080/healthz
```

Day document, real output from `curl` against a running server for `2026-03-20` (`waqt times -json` prints the same shape):

```json
{
  "date": "2026-03-20",
  "hijri": {
    "day": 1,
    "month": 10,
    "month_name": "Shawwal",
    "year": 1447,
    "formatted": "1 Shawwal 1447 AH"
  },
  "location": {
    "name": "Mecca",
    "latitude": 21.42,
    "longitude": 39.83,
    "timezone": "Asia/Riyadh"
  },
  "method": "umm_al_qura",
  "asr": "standard",
  "timings": {
    "imsak": "2026-03-20T04:59:00+03:00",
    "fajr": "2026-03-20T05:09:00+03:00",
    "sunrise": "2026-03-20T06:25:00+03:00",
    "dhuhr": "2026-03-20T12:28:00+03:00",
    "asr": "2026-03-20T15:53:00+03:00",
    "sunset": "2026-03-20T18:32:00+03:00",
    "maghrib": "2026-03-20T18:32:00+03:00",
    "isha": "2026-03-20T20:02:00+03:00",
    "midnight": "2026-03-21T00:28:00+03:00"
  }
}
```

The `timings` object always contains `imsak`, `fajr`, `sunrise`, `dhuhr`, `asr`, `sunset`, `maghrib`, `isha` and
`midnight`.

Security headers on every response: `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`. The
root page also sends a strict `Content-Security-Policy` that allows only same-origin resources and no inline script.

### Calendar feed

`/calendar.ics` returns `text/calendar; charset=utf-8`. Each prayer is a short event, and each alarm in
`WAQT_ICS_ALARM_MINUTES` becomes a `VALARM`. Identifiers are stable across requests, so calendar clients update
existing events rather than duplicating them. Polar days are skipped.

To subscribe in Google Calendar: choose **Other calendars**, then **+**, then **From URL**, and enter
`https://<public-host>/calendar.ics?token=<WAQT_ICS_TOKEN>`.

### Exposing the calendar safely

`WAQT_ICS_TOKEN` protects `/calendar.ics` and nothing else. `/api/v1/*`, the web page, the widget and `/metrics` (if enabled) are
unauthenticated, and the API reports your location (rounded to `WAQT_API_COORD_DECIMALS`, default 2 decimals). When a tunnel
or reverse proxy makes Waqt reachable from the internet, forward only the feed path.

Cloudflare Tunnel (`config.yml`), with a catch-all that answers 404 for everything else:

```yaml
ingress:
  - hostname: waqt.example.com
    path: ^/calendar\.ics$
    service: http://127.0.0.1:8080
  - service: http_status:404
```

Caddy:

```
waqt.example.com {
    @feed path /calendar.ics
    reverse_proxy @feed 127.0.0.1:8080
    respond 404
}
```

nginx:

```
location = /calendar.ics { proxy_pass http://127.0.0.1:8080; }
location / { return 404; }
```

Also keep `WAQT_ICS_TOKEN` at 16 or more random characters, serve over HTTPS, and keep `WAQT_METRICS` off for public hosts.

Caveats:

- **Reachability.** Google's servers fetch the URL, so a LAN address will not work. Expose Waqt through a reverse proxy or a tunnel such as Cloudflare Tunnel.
- **Exposure.** The token covers `/calendar.ics` only; the API and web page have no authentication. Follow [Exposing the calendar safely](#exposing-the-calendar-safely) so that only the feed is reachable from outside.
- **Token.** Without `WAQT_ICS_TOKEN` anyone who finds the URL can read the feed. With it, the subscription URL itself is a secret. Do not paste it into public places.
- **Refresh.** Google decides when it refetches subscribed calendars, and you cannot change that. Changes, including a new year or a changed location, can take many hours to appear. The project's notes put this at roughly 8 to 24 hours; check current Google documentation for the exact behaviour.
- **Alarms.** Subscribed calendars do not reliably pass on alarms. Use the notifier (ntfy, Discord or webhook) for alerts that must arrive on time, and treat `VALARM` as a best-effort extra.

## Notifications

Each channel sends one message per prayer and offset. Every send has a 10 s timeout and up to two retries
(after 1 s and 3 s) on network errors and 5xx responses. Redirects are not followed. Delivery is therefore at least once: if a request reached the target but its response was lost, the retry can produce a duplicate notification.

- **ntfy.** Plain-text POST to the topic URL, with `Title`, `Tags: mosque` and `Priority: default` headers. A token adds `Authorization: Bearer`.
- **Discord.** JSON `{"username":"Waqt","content":...,"allowed_mentions":{"parse":[]}}` to the webhook (mentions such as `@everyone` never ping). A 429 response is honoured once, using its `retry_after`.
- **Generic webhook.** JSON `{"event":"prayer","prayer","time","minutes_before","location","hijri"}`. A token adds `Authorization: Bearer`.

The scheduler checks yesterday, today and tomorrow. A trigger that is more than 90 s late (after a restart or a stall)
is skipped. Triggers that share the same minute (for example Sunset and Maghrib) are all sent, once each. With `WAQT_STATE_FILE` set, the last fired time and the keys fired at that instant are saved atomically (temp file plus rename, mode 0600),
and only when something fires. This keeps writes rare, which suits SD cards. A missing or corrupt state file starts
fresh. Each attempt is logged with the channel name only, never the URL or token.

## Metrics

Enable with `WAQT_METRICS=true`. Labels are bounded so the series count stays small.

| Metric | Labels | Meaning |
| --- | --- | --- |
| `waqt_build_info` | `version`, `goversion` | Always 1 |
| `waqt_http_requests_total` | `route`, `code` | Requests by mux pattern (such as `GET /api/v1/today`) and status |
| `waqt_next_prayer_timestamp_seconds` | `prayer` | Unix time of the next obligatory prayer, updated when `/api/v1/next` is called |
| `waqt_notifications_total` | `channel` (`ntfy`, `discord`, `webhook`), `result` (`ok`, `error`) | Notification attempts |

## Glance widget

`GET /widget` returns an HTML fragment with the next prayer highlighted, a relative countdown (`in 1h 23m`), the
Hijri date and the day's prayers in 24-hour time. It contains no JavaScript and sends `Cache-Control: max-age=60`.

Add this to a Glance page ([`examples/glance.yml`](examples/glance.yml)):

```yaml
- type: extension
  title: Prayer Times
  url: http://waqt:8080/widget
  cache: 1m
  allow-potentially-dangerous-html: true
```

`allow-potentially-dangerous-html` is required because the widget returns HTML. Waqt escapes every value it renders.
The URL must be reachable from the Glance container: use the service name on a shared Docker network, or the host address.

**Assumption to verify.** The Glance extension contract was not checked against the live Glance documentation when
this widget was built, because the documentation could not be fetched. The code assumes the headers
`Widget-Title` (from `WAQT_WIDGET_TITLE`) and `Widget-Content-Type: html`, and uses Glance's built-in utility classes
(`list`, `list-gap-10`, `flex`, `justify-between`, `size-h3`, `size-h4`, `color-highlight`, `color-subdue`,
`color-negative`, `margin-block-10`). Check these against your Glance version. The header assumption is recorded in
a comment in `internal/server/widget.go`.

## Accuracy

- **Method.** Times are computed in UTC and converted with the location's time zone, so daylight saving changes are handled automatically. The solar position uses the Meeus low-order series rather than PrayTimes' own series, which was about two minutes off for Asr.
- **Reference.** [adhanpy](https://pypi.org/project/adhanpy/) 1.0.5 generated 360 fixture cases in `testdata/fixtures/prayer_times.json`: six cities (Mecca, Toronto, London, Jakarta, Oslo, Chicago), nine dates including DST transitions and a leap day, both Asr schools, Umm al-Qura, and all three high-latitude rules. `TestAccuracyAgainstReference` in [`internal/prayer/accuracy_test.go`](internal/prayer/accuracy_test.go) requires every prayer to agree within 1 minute, or 2 minutes for latitudes above 55 degrees and for Moonsighting. The largest observed deviation is 1 minute.
- **Not covered by the reference.** adhanpy has no Tehran, Gulf or Jafari midnight, so those methods have sanity tests only (ordering, and Isha equal to Maghrib plus 90 minutes for Gulf).
- **Umm al-Qura.** Isha is a fixed 90 minutes after Maghrib. The +30 minute Ramadan adjustment that some printed tables use is not applied.
- **Regenerating fixtures.** See [`scripts/README.md`](scripts/README.md). `go test` never runs the generators or touches the network.

### High latitudes

At high latitudes, the twilight angles for Fajr and Isha may not be reached on some dates. `WAQT_HIGH_LAT` chooses how to bound them:

- `middle_of_night` (default): the twilight portion is half the night.
- `one_seventh`: one seventh of the night.
- `angle_based`: a portion derived from the twilight angle.
- `none`: no adjustment. Where a twilight angle is never reached, the day returns an error (422 from the API).

Where the sun does not rise or set at all on a date, the API returns 422, the calendar skips that day, and the notifier skips it with a warning. `waqt check-config` warns when the latitude is above 60.

### Hijri dates

Hijri dates come from the tabular (arithmetic) Islamic civil calendar, which Node's ICU `islamic-civil` calendar also uses. The fixtures require exact matches for 414 dates from 1990 to 2077. The tabular calendar is a model, not moon sighting, so it can differ from the day a local authority announces by one or two days. Use `WAQT_HIJRI_OFFSET` (-2 to 2) to shift it. The shift applies to the Gregorian date before conversion. Prayer times are not affected.

## FAQ

**My mosque's times differ from Waqt's.** Mosques choose their own method, Asr school and adjustments, and many publish fixed timetables. Set `WAQT_METHOD`, `WAQT_ASR` and the `WAQT_ADJUST_*` values to match theirs. Differences of a minute or two can also come from rounding, since Waqt rounds only at output.

**What happens in polar regions?** Days when the sun does not rise or set return 422 from the API. The calendar skips those days, and the notifier skips them with a warning. Consider `WAQT_HIGH_LAT` and a `custom` method if you live far north or south.

**Why is there no +30 minute Isha during Ramadan for Umm al-Qura?** That adjustment is not applied. Isha is a flat 90 minutes after Maghrib at all times of year.

**How much does it use on a Raspberry Pi?** The binary has no runtime dependencies and sits idle unless a request or a notification is due. I measured about 11 MB resident after a few requests on an x86-64 Linux build. I did not measure on a Raspberry Pi, so treat that as a rough guide.

**Why no GoReleaser?** The build is a plain `go build` with three `-X` version flags. The Makefile's `cross` target and the CI build matrix already produce the binaries, and buildx produces the image. GoReleaser would add a tool to maintain for little gain.

**Can I use this outside the homelab?** Yes. It is a standard HTTP server. Put it behind a reverse proxy with TLS, keep `WAQT_ICS_TOKEN` set if the calendar is public, and leave `WAQT_METRICS` off unless the endpoint is protected.

## Development

```sh
cd waqt
make test          # go test ./...
make race          # go test -race ./...
make vet fmt-check
make build         # bin/waqt
make cross         # dist/ for linux/amd64, linux/arm64, linux/arm/v7
```

The module is standard library only (`go 1.24`, no `require` lines). CI runs staticcheck, the test matrix and the
image build. See [`../.github/workflows/waqt-ci.yml`](../.github/workflows/waqt-ci.yml). The workflow runs only on
pushes to `main`, `waqt-v*` tags and pull requests that touch `waqt/`. It has no schedule.

Contribution guidelines are in [CONTRIBUTING.md](CONTRIBUTING.md). Vulnerability reports go to [SECURITY.md](SECURITY.md).
Release history is in [CHANGELOG.md](CHANGELOG.md).

## Credits

- Solar and prayer time calculation follows the [PrayTimes.org](http://praytimes.org/) approach, and the method definitions follow [adhan](https://github.com/batoulapps/adhan-js). The Moonsighting Committee seasonal twilight is ported from adhan-js.
- [adhan-js](https://github.com/batoulapps/adhan-js) is MIT-licensed. [adhanpy](https://pypi.org/project/adhanpy/) generated the accuracy fixtures.
- Hijri fixtures were checked against Node's built-in ICU calendar.
- Glance is the dashboard this widget targets: [glanceapp/glance](https://github.com/glanceapp/glance).

## License

MIT. See [LICENSE](LICENSE).
