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
