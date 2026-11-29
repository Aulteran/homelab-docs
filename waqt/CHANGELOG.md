# Changelog

All notable changes to Waqt are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- Go module scaffold (`github.com/Aulteran/homelab-docs/waqt`, standard library only) with the `waqt` CLI
  dispatcher: `serve` (default), `times`, `check-config`, `healthcheck` and `version`. The first three
  are placeholders that exit 1 until their phases land.
- `internal/version` package carrying `Version`, `Commit` and `Date`, set at link time.
- Makefile with `build`, `test`, `race`, `vet`, `fmt`, `fmt-check`, `lint`, `cross`, `run`, `fixtures`,
  `docker` and `clean` targets. `cross` builds linux/amd64, linux/arm64 and linux/arm/v7.
- Test CI workflow (`.github/workflows/waqt-ci.yml`) running gofmt, vet, race tests and staticcheck.
