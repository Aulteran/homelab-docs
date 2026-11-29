# Waqt

Waqt (وقت, "time") is a self-hosted, privacy-first Islamic prayer times server for homelabs. It ships as a
single static Go binary that does all calculation locally.

> Status: early development. Only the CLI scaffold exists so far; see `CHANGELOG.md` for progress.

## Build

```sh
make build      # bin/waqt for the host platform
make test       # go test ./...
make cross      # dist/ binaries for linux/amd64, linux/arm64 and linux/arm/v7
./bin/waqt version
```

## License

MIT. See `LICENSE`.
