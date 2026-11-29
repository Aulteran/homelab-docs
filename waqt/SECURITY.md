# Security Policy

## Supported versions

Waqt is pre-1.0. Only the latest released version receives security fixes. Right now that is `0.1.0`, listed in
[CHANGELOG.md](CHANGELOG.md).

| Version | Supported |
| --- | --- |
| 0.1.x | Yes |
| Earlier, unreleased builds | No |

## Reporting a vulnerability

Please do not report security problems in a public issue or pull request.

Report them privately through GitHub's private vulnerability reporting for the
[`Aulteran/homelab-docs`](https://github.com/Aulteran/homelab-docs) repository (the **Security** tab, then
**Report a vulnerability**). Include:

- the Waqt version (`waqt version`) and how it was deployed (binary, container image, systemd);
- the steps to reproduce, and what an attacker could do with them;
- whether the issue needs a configured secret, a notification target or network access to the server.

This is a volunteer project, so there is no guaranteed response time. Fixes ship in a new `waqt-v*` tag and are
recorded in the changelog.

## What is in scope

- Leaking a configured secret: calendar token, ntfy topic URL or token, Discord webhook, webhook token, or any value that should be redacted in `check-config`, logs or error messages.
- Authentication weaknesses in the calendar token check.
- Cross-site scripting or HTML injection in the web page or the Glance widget.
- Request handling that lets a client read data it should not, crash the process, or exhaust resources (oversized queries or headers, unbounded caches or sleeps).
- Notifier behaviour that sends a bearer token to an unintended host, such as through a redirect.
- Any way for calculation to make outbound requests.

## What is out of scope

- Exposing the server directly to the internet without TLS or access control. Waqt is designed to sit behind a reverse proxy or tunnel.
- The calendar feed being readable when `WAQT_ICS_TOKEN` is unset. The token is optional by design.
- Anyone who can already read the Waqt configuration file or environment, or the container's secrets.
- Denial of service from unlimited request volume against a single homelab instance.

## Design notes for reviewers

- Secrets come only from environment variables or `*_FILE` paths and are never read from the JSON file. Setting `X` and `X_FILE` together is an error.
- Token comparison is constant-time, over SHA-256 digests of both values.
- Logs never include query strings, secret values or notification URLs.
- Outbound HTTP is limited to configured notification targets. Redirects are not followed, which keeps bearer tokens from reaching another host.
- The image runs as UID 65532 (distroless `nonroot`). The compose file adds a read-only root filesystem, drops all capabilities and sets `no-new-privileges`. The systemd unit uses a dynamic user and a restrictive sandbox.
