# Waqt build tooling. Run every target from the waqt/ directory.

MODULE  := github.com/Aulteran/homelab-docs/waqt
GO      ?= go
BIN     := bin/waqt
DIST    := dist
# Python with adhanpy installed (see scripts/README.md).
ORACLE_PYTHON ?= /tmp/waqt-oracle/bin/python

VERSION ?= $(or $(shell git describe --tags --match 'waqt-v*' --always --dirty 2>/dev/null | sed 's/^waqt-//'),dev)
COMMIT  ?= $(or $(shell git rev-parse --short HEAD 2>/dev/null),unknown)
DATE    ?= $(shell date -u +%Y-%m-%dT%H:%M:%SZ)

LDFLAGS := -s -w \
	-X $(MODULE)/internal/version.Version=$(VERSION) \
	-X $(MODULE)/internal/version.Commit=$(COMMIT) \
	-X $(MODULE)/internal/version.Date=$(DATE)

.PHONY: all build test race vet fmt fmt-check lint cross run fixtures docker clean

all: fmt-check vet test build

build:
	$(GO) build -trimpath -ldflags "$(LDFLAGS)" -o $(BIN) ./cmd/waqt

test:
	$(GO) test ./...

race:
	$(GO) test -race ./...

vet:
	$(GO) vet ./...

fmt:
	gofmt -w .

fmt-check:
	@test -z "$$(gofmt -l .)" || { echo "gofmt needed for:"; gofmt -l .; exit 1; }

lint: vet
	@if command -v staticcheck >/dev/null 2>&1; then \
		staticcheck ./...; \
	else \
		echo "staticcheck not on PATH; skipping (CI runs it)"; \
	fi

cross:
	@mkdir -p $(DIST)
	GOOS=linux GOARCH=amd64 CGO_ENABLED=0 $(GO) build -trimpath -ldflags "$(LDFLAGS)" -o $(DIST)/waqt-linux-amd64 ./cmd/waqt
	GOOS=linux GOARCH=arm64 CGO_ENABLED=0 $(GO) build -trimpath -ldflags "$(LDFLAGS)" -o $(DIST)/waqt-linux-arm64 ./cmd/waqt
	GOOS=linux GOARCH=arm GOARM=7 CGO_ENABLED=0 $(GO) build -trimpath -ldflags "$(LDFLAGS)" -o $(DIST)/waqt-linux-armv7 ./cmd/waqt

run: build
	./$(BIN)

fixtures:
	$(ORACLE_PYTHON) scripts/gen_fixtures.py > testdata/fixtures/prayer_times.json
	node scripts/gen_hijri_fixtures.mjs

docker:
	docker build --build-arg VERSION=$(VERSION) -t ghcr.io/aulteran/waqt:$(VERSION) .

clean:
	rm -rf bin $(DIST)
