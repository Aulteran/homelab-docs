# Contributing to Waqt

Thanks for helping. Waqt is a small, dependency-free Go server, so most changes are easy to review. This guide covers
the setup, the checks every change must pass, and the project rules that matter most.

Waqt lives in the `waqt/` directory of the [`Aulteran/homelab-docs`](https://github.com/Aulteran/homelab-docs)
monorepo. Run every command from `waqt/`. The repository root has no `go.mod`.

## Setup

You need Go 1.24 or newer. Nothing else is required: the module uses the standard library only.

```sh
cd waqt
make build      # bin/waqt
make test       # go test ./...
```

Tests run offline and do not need network access or Docker.

## Checks before every commit

Run these from `waqt/`. They match the required local gates, and CI runs them again:

```sh
test -z "$(gofmt -l .)"
go vet ./...
go test -race ./...
go build ./...
GOOS=linux GOARCH=arm64 CGO_ENABLED=0 go build -o /tmp/waqt-arm64 ./cmd/waqt
```

CI also runs staticcheck. If it is on your `PATH`, `make lint` runs it locally. Otherwise the CI result is the check.

## Dependencies

- Do not add third-party Go modules. There must be no `require` lines in `go.mod`, and no `go get`.
- If you find something the standard library cannot do cleanly, open an issue first.

## Project rules

These rules come from the design. Please keep them when you change code or docs.

- **Local calculation.** Prayer times are computed in-process. Do not add a code path that calls an external API for calculation. Only the notifier makes outbound HTTP, and only to configured targets.
- **Secrets.** Never commit a token, webhook URL, ntfy topic or real `waqt.env`. Secrets come only from `WAQT_*` environment variables or `*_FILE` paths, never from the JSON file. Never log a URL or token. Error messages must not echo secret values, and `Redacted()` must keep showing them as `***set***`. Tests may use obviously fake values such as `s3cret-token`.
- **Logging.** Request logs contain the method, route pattern, status and duration only. Never log the path or query string.
- **Locations.** Examples, fixtures and docs use neutral locations. The example location is Mecca (21.4225, 39.8262, `Asia/Riyadh`). Do not use a personal or home location anywhere in the repository.
- **Compatibility.** Keep exported signatures stable. If you change one, update every caller and test in the same commit.
- **Exported identifiers need doc comments.** Each exported type, function, method, variable and constant needs a comment that starts with its name.
- **Calculation changes.** Engine changes must keep `TestAccuracyAgainstReference` passing without loosening its tolerance. Fix the engine, not the tolerance.
- **Fixtures.** The generated files under `testdata/` are reproducible. If you regenerate them, use the same oracle versions recorded in the files, and see [`scripts/README.md`](scripts/README.md).
- **Config.** Add a new variable to `internal/config` (`env.go`, `validate.go` and `config.go`), to `examples/waqt.env.example`, and to the README configuration tables in the same change.
- **Routes.** Register new routes in `internal/server` through a `registerXxx` method, using Go 1.22 `ServeMux` patterns, and document them in the README API table.

## Commits and pull requests

- Use conventional commits scoped to `waqt`, for example `feat(waqt): add prayer time engine`. Keep one logical change per commit where you can.
- Add a bullet under `## [Unreleased]` in [`CHANGELOG.md`](CHANGELOG.md) for every user-visible change, following [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
- Keep pull requests inside `waqt/`. The one file outside it that belongs to Waqt is the CI workflow, `.github/workflows/waqt-ci.yml`.
- Describe what changed and why, and note any deliberate deviation from the rules above.

## Reporting bugs and security issues

- Ordinary bugs and feature requests: open an issue in the monorepo with the Waqt version (`waqt version`), your configuration with secrets removed (`waqt check-config` already redacts them), and the steps to reproduce.
- Security problems: do not open a public issue. Follow [SECURITY.md](SECURITY.md).
