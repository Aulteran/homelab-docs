# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-11-29

- Scaffold the `edgecheck` package, pyproject, lint/type/test tooling, and the `edgecheck version` command.
- Add pydantic models, YAML config loader, accepted-risk baseline and secret redaction.
- Add bundled Cloudflare IP ranges, IP classification, probe protocols and recording test fakes.
- Add real DNS (dnspython), TLS (ssl), HTTP (httpx) and TCP probes plus a throttled, memoizing `CachedProbes` wrapper.
- Add Cloudflare DNS, Nginx Proxy Manager and static collectors, `make_api_client`, and `build_inventory` (domain boundary, include/exclude globs).
- Add the check framework (`CheckContext`, `HostCheck`/`InventoryCheck`, registry, `SkipCheck`) and the `ORIGIN_EXPOSED` and `PRIVATE_IP_PUBLISHED` DNS checks; `make_ctx` test helper now builds a real `CheckContext`.
- Add the TLS checks (`TLS_EXPIRY`, `TLS_INVALID`, `TLS_LEGACY_PROTOCOL`) and HTTP checks (`HTTPS_REDIRECT`, `SECURITY_HEADERS`, `BANNER_LEAK`), all probe-based.
- Add the Nginx Proxy Manager checks (`NPM_SSL_NOT_FORCED`, `NPM_NO_BLOCK_EXPLOITS`, `NPM_NO_HSTS`, `NPM_ADMIN_EXPOSED`, `NPM_CERT_EXPIRY`) and the opt-in `RISKY_PORT_OPEN` check with a fixed port list.
- Add the scan engine (`select_checks`, `run_scan`, `build_probes`), baseline application, the `scan`/`init`/`checks`/`baseline` commands and the rich terminal report; non-table formats are registered lazily and arrive in a later phase.
- Add the JSON, Markdown (escaped for GitHub step summaries), SARIF 2.1.0 and self-contained HTML reporters with golden-file tests (`UPDATE_GOLDEN=1` regenerates); `-f json|markdown|sarif|html` now work.
- Add a multi-stage non-root Dockerfile (python:3.13-slim, uid 10001), a `.dockerignore`, a repo-root CI workflow (lint, test matrix, sdist/wheel and image build), and an example `workflow_dispatch` scan workflow with SARIF upload and a step summary.
- Add the user-facing documentation: a full README (install, quick start, Cloudflare and NPM setup, checks table, baseline workflow, CI usage, exit codes, ethics and scope), `docs/configuration.md`, the generated `docs/checks.md`, `CONTRIBUTING.md` and `SECURITY.md`.

### Security

Hardening from an independent security review, before the first release:

- Probes only connect to publicly routable addresses (public or Cloudflare). DNS answers that are loopback, private, link-local, multicast or otherwise reserved are skipped, so a hostile CNAME cannot aim TLS/HTTP probes at internal services or cloud metadata. `classify_ip` unwraps IPv4-mapped, NAT64 and 6to4 addresses and has a new `reserved` class; documentation ranges still classify as public.
- Reports contain origin IPs: add `scan --redact-ips` (masks IPs in every format, including fingerprints), stop labelling findings as "home IP", drop the `$GITHUB_STEP_SUMMARY` step from the example workflow and warn in the README that reports must not be posted publicly.
- The example workflow scopes the Cloudflare token to the scan step and installs from a pinned tag or commit with SHA-pinned actions (placeholders).
- Secrets: pretty (locals-printing) tracebacks are disabled, unexpected errors print the exception type only, the typer floor is raised, and Cloudflare tokens are BOM/whitespace-stripped and validated without echoing them.
- Terminal escape injection: control characters, ANSI/OSC sequences and bidi overrides are stripped, and lengths capped, on every finding, warning and detail string.
- HTTP probe: overall per-fetch deadline, `Accept-Encoding: identity`, redirects must keep scheme, host and port (only the canonical http to https upgrade is followed), and malformed redirect targets are handled.
- Hostnames from collectors and the config are validated; invalid names are dropped with a warning.
- Throttling is per connect IP rather than per hostname, and `scan.concurrency` (64), `scan.per_host` (8) and `scan.timeout` (60) are bounded.
- NPM credentials are refused over plain http to non-local hosts unless `sources.npm.allow_insecure_http: true`.
- `-o`, `baseline` and `init` refuse to write through a symlink. Docker and CI base images stay on tags (digest pinning is noted in comments).
