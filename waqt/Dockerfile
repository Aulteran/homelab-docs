# syntax=docker/dockerfile:1

# Supply chain: for reproducible, tamper-evident builds pin both base images by
# digest (FROM image:tag@sha256:...) and let Dependabot/Renovate bump them.
#
# Build stage runs on the native builder and cross-compiles for TARGETOS/TARGETARCH.
FROM --platform=$BUILDPLATFORM golang:1.24-alpine AS build

ARG TARGETOS
ARG TARGETARCH
ARG VERSION=dev
ARG COMMIT=unknown
ARG DATE=unknown

WORKDIR /src
COPY go.mod ./
COPY . ./

RUN mkdir -p /out/data \
 && CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH \
    go build -trimpath \
      -ldflags "-s -w \
        -X github.com/Aulteran/homelab-docs/waqt/internal/version.Version=${VERSION} \
        -X github.com/Aulteran/homelab-docs/waqt/internal/version.Commit=${COMMIT} \
        -X github.com/Aulteran/homelab-docs/waqt/internal/version.Date=${DATE}" \
      -o /out/waqt ./cmd/waqt

# Final image: no shell, no package manager, runs as the distroless nonroot user (UID 65532).
FROM gcr.io/distroless/static-debian12:nonroot

# Pre-create /data owned by the nonroot user so a fresh named volume is writable.
COPY --from=build --chown=65532:65532 /out/data /data
COPY --from=build /out/waqt /waqt

USER nonroot:nonroot

ENV WAQT_LISTEN=0.0.0.0:8080 \
    WAQT_STATE_FILE=/data/state.json

VOLUME /data
EXPOSE 8080

# Distroless has no curl or shell, so the binary probes its own /healthz.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD ["/waqt", "healthcheck"]

ENTRYPOINT ["/waqt"]
