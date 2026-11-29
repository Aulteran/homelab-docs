# Security policy

## Supported versions

Only the latest released minor version of edgecheck receives security fixes. Right now that is
`0.1.x`.

## Reporting a vulnerability

Please **do not open a public issue** for a security problem.

Report it privately with GitHub's private vulnerability reporting: open the `Aulteran/homelab-docs`
repository, go to the **Security** tab, and choose **Report a vulnerability**. Include:

- the edgecheck version (`edgecheck version`) and how you installed it;
- the steps or a minimal config that reproduces the problem;
- the impact you expect, and whether any credential or IP address was exposed.

Use `example.com` and documentation IP ranges (192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24) in
any reproduction. Never send real tokens, real home IPs or real reports.

The maintainer acknowledges reports as soon as practical. Confirmed fixes ship in a patch release, and
the CHANGELOG describes the issue without exploit details until users have had a chance to update.

## Scope

In scope:

- leaking Cloudflare, NPM or other credentials, through output, logs, reports, exception messages or
  the baseline file;
- scanning or probing a host outside the configured `domains` boundary, or accepting arbitrary
  targets from the command line;
- unsafe handling of certificates or HTTP responses (for example disabling verification by default);
- flaws in the released container image or the CI workflow in this folder.

Out of scope:

- findings that edgecheck reports about your own infrastructure (those are the tool working);
- problems that only appear when you explicitly turn verification off (`verify_tls: false`) and
  then rely on that connection for trust;
- denial of service through very large inputs on your own machine.

## How reports and probes are kept safe

- Reports contain origin IPs; `--redact-ips` masks every IP literal in every output format. The
  example workflow never writes a step summary and scopes the token to the scanning step.
- Live probes connect only to publicly routable addresses; loopback, private, link-local,
  multicast and reserved DNS answers (including IPv4-mapped and NAT64 forms) are never probed.
- Text that comes from remote servers or NPM is stripped of control characters, escape sequences
  and bidi overrides, and length-capped, before it can reach a terminal or report.
- Unexpected errors are reported by exception type only, and tracebacks never show local variables.

## How credentials are handled

- Tokens and passwords are read from environment variables or a token file named in the config. They
  are never stored in the config, the baseline or a report.
- Secret values are held as pydantic `SecretStr` and are registered with the redaction module, so
  error messages and reports replace them.
- Headers, request bodies and tokens are not logged. Collector errors contain only a generic message
  and the exception type name.
- API clients verify TLS certificates by default. Turning that off for NPM is an explicit setting that
  produces a warning on every run.
- Test certificates are generated at run time and never committed. The repository ignores `*.pem`,
  `*.key` and `.env*` files.
