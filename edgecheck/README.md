# edgecheck

`edgecheck` is a defensive command-line tool that audits the **public edge of domains you own**.
It answers one question: *what can the internet see about my domains, and is any of it a mistake?*

It looks for origin IPs leaking past Cloudflare, private addresses published in public DNS,
expiring or invalid TLS certificates, plaintext HTTP, weak security headers, admin panels
published through Nginx Proxy Manager, and (opt-in) risky management ports on public IPs.

> **Reports contain your origin IP addresses.** A finding such as `ORIGIN_EXPOSED` names the exact
> IP that is leaking, and other findings can name private addresses and internal upstream hosts.
> **Never post a report publicly**: not in a public issue, a public repository, a public workflow
> log or step summary, or a chat room. Treat reports like credentials. If you must share one,
> run with `--redact-ips` first (see [Sharing reports safely](#sharing-reports-safely)).

> **Where this lives.** edgecheck is developed in the `Aulteran/homelab-docs` monorepo, in the
> `edgecheck/` folder. Every path in this README is relative to that folder. Install it from the
> subfolder (see [Install](#install)); the monorepo's other contents are unrelated.

![Demo screenshot placeholder](docs/img/demo.png)
<!-- Add a terminal screenshot at docs/img/demo.png. The file is not committed yet. -->

## Features

- **Inventory from your sources.** Reads DNS records from the Cloudflare API, proxy hosts from
  Nginx Proxy Manager (NPM), and hosts you list by hand. Nothing outside `domains` is ever audited.
- **DNS exposure.** Flags origin IPs that are published without the Cloudflare proxy, and private
  or CGNAT/Tailscale addresses in public records.
- **TLS and HTTP hygiene.** Certificate expiry and validity, legacy protocol support, HTTP to HTTPS
  redirects, security headers and version banners.
- **NPM hygiene.** Forced HTTPS, exploit blocking, HSTS, admin ports and certificate expiry.
- **Accepted-risk baseline.** Record a decision once, with a reason and optional expiry, and keep
  CI green without hiding new findings.
- **CI-friendly output.** Terminal table, JSON, Markdown, SARIF 2.1.0 (for GitHub code scanning)
  and a self-contained HTML report. `--redact-ips` masks every IP address in any of them.
- **Predictable exit codes.** `0` clean, `1` finding at or above the threshold, `2` configuration
  or access error.

## Install

Requires Python 3.12 or newer.

```bash
# From the homelab-docs monorepo, straight from GitHub (isolated install with pipx)
pipx install "git+https://github.com/Aulteran/homelab-docs#subdirectory=edgecheck"

# From a local checkout of this folder
pipx install .

# Or run the container image (non-root, uid 10001). Build from the monorepo root.
docker build -t edgecheck:dev edgecheck
docker run --rm -e CLOUDFLARE_API_TOKEN -v "$PWD:/work" edgecheck:dev scan -c edgecheck.yaml
```

Check the install with `edgecheck version`.

## Quick start

```bash
edgecheck init                  # writes ./edgecheck.yaml (refuses to overwrite; use --force)
$EDITOR edgecheck.yaml          # set `domains` to the domains you own
export CLOUDFLARE_API_TOKEN=... # see "Cloudflare token" below
edgecheck scan                  # terminal report; exit code reflects findings
```

Every configuration option is documented in [docs/configuration.md](docs/configuration.md).

## Cloudflare token

edgecheck only needs read access to zones and DNS records.

1. In the Cloudflare dashboard, open **My Profile**, then **API Tokens**.
2. Choose **Create Token**, then **Create Custom Token**.
3. Add two permissions: **Zone / Zone / Read** and **Zone / DNS / Read**.
4. Under zone resources, limit the token to the zones you want audited.
5. Create the token and store it as the environment variable named in `sources.cloudflare.token_env`
   (default `CLOUDFLARE_API_TOKEN`), or in a file named by `sources.cloudflare.token_file`.

edgecheck never writes to Cloudflare, never prints the token, and does not call the token
verification endpoint. A `401` or `403` from the API is reported as a configuration error (exit 2)
that names the required permissions.

## Nginx Proxy Manager setup

Enable `sources.npm` to audit proxy hosts and their certificates.

1. In NPM, create a dedicated user with the smallest role that can read proxy hosts and
   certificates. Do not reuse your admin login.
2. Export the NPM URL (LAN or Tailscale address is fine), identity and secret:
   `NPM_URL`, `NPM_IDENTITY`, `NPM_SECRET` (the variable names are configurable).
3. Set `sources.npm.enabled: true`. If NPM uses a self-signed certificate on the LAN, set
   `verify_tls: false` deliberately; edgecheck prints a warning every time it does.
4. Use an `https://` URL, or a LAN/Tailscale address. edgecheck **refuses** to send the NPM login
   over plain `http://` to a non-local host (a public name or address) and exits `2`. If you
   really must, set `sources.npm.allow_insecure_http: true`; credentials then travel unencrypted
   and edgecheck warns on every run.

edgecheck logs in once per run and never stores the credentials.

## Checks

Each check has a default severity. Some checks lower or raise it based on context (for example
`ORIGIN_EXPOSED` is critical when the IP is one of your `home_ips`). Full rationale and fix advice
for every check is in [docs/checks.md](docs/checks.md), generated from the code.

| ID | Default severity | What it looks for |
|---|---|---|
| `ORIGIN_EXPOSED` | high | An origin IP published without the Cloudflare proxy, or a public IP that a proxied name resolves to. |
| `PRIVATE_IP_PUBLISHED` | medium | RFC 1918, CGNAT/Tailscale, loopback or link-local addresses in public DNS. |
| `TLS_EXPIRY` | medium (high under 7 days) | A certificate that expires within the warning or failure window. |
| `TLS_INVALID` | high | An expired, untrusted or hostname-mismatched certificate. |
| `TLS_LEGACY_PROTOCOL` | medium | The server still accepts TLS 1.0 or 1.1. |
| `HTTPS_REDIRECT` | medium | Plain HTTP that does not redirect to HTTPS. |
| `SECURITY_HEADERS` | low (medium for missing HSTS) | Missing or weak HSTS, `X-Content-Type-Options`, frame protection, `Referrer-Policy`, CSP. |
| `BANNER_LEAK` | low | `Server` version numbers or `X-Powered-By`-style headers. |
| `NPM_SSL_NOT_FORCED` | medium | An enabled NPM proxy host with no certificate or without forced SSL. |
| `NPM_NO_BLOCK_EXPLOITS` | low | NPM "Block Common Exploits" is off. |
| `NPM_NO_HSTS` | low | An NPM host with a certificate but no HSTS. |
| `NPM_ADMIN_EXPOSED` | high (low behind an access list) | An admin port (81, 2375, 8006, 9000, 9443) published through NPM. |
| `NPM_CERT_EXPIRY` | medium (high under 7 days) | The origin certificate NPM serves is close to expiry. |
| `RISKY_PORT_OPEN` | high (critical for 2375) | Opt-in (`--ports`): a management port accepts TCP connections on a public IP you publish. |

List them locally with `edgecheck checks`, or as Markdown with `edgecheck checks --format markdown`.

## Accepted risks (baseline)

Some exposure is intentional. A media server that must bypass the proxy is one example. Record it
once instead of ignoring the check:

```bash
edgecheck baseline -c edgecheck.yaml
# writes .edgecheck-baseline.yaml; every new entry has reason "TODO: explain why ..."
```

Replace each `TODO` with a real reason, then commit the file. A baseline entry looks like this:

```yaml
version: 1
accepted:
  - check: ORIGIN_EXPOSED
    host: media.example.com
    key: "198.51.100.10"
    reason: "Media streaming must bypass the Cloudflare proxy"
    expires: 2027-06-30
```

- `host` is a glob. Omitting `key` matches every finding of that check on the host.
- An expired entry no longer suppresses anything and produces a warning.
- A reason starting with `TODO` still suppresses, but produces a warning until you replace it.
- Baselined findings stay visible in the report under "suppressed".

## Output formats and exit codes

```bash
edgecheck scan -f table                 # default: colour terminal report
edgecheck scan -f json -o report.json   # machine-readable
edgecheck scan -f markdown -o report.md # keep it private: it names your origin IPs
edgecheck scan -f markdown --redact-ips # same report with every IP replaced by [ip-N]
edgecheck scan -f sarif -o edgecheck.sarif
edgecheck scan -f html -o report.html   # single file, no external resources
```

| Exit code | Meaning |
|---|---|
| `0` | No active finding at or above `--fail-on` (default `medium`, or `scan.fail_on`). |
| `1` | At least one active finding at or above the threshold. |
| `2` | Configuration, usage or collector error (for example a rejected API token). |

Machine output goes to stdout unless you pass `-o`. Progress and warnings go to stderr. `-o` never
follows a symbolic link: if the target path is a symlink, edgecheck refuses to write.

### Sharing reports safely

`--redact-ips` replaces every IPv4 and IPv6 address in the terminal table, JSON, Markdown, SARIF
and HTML output (messages, evidence, warnings and finding keys) with a stable placeholder such as
`[ip-1]`. The same address always gets the same placeholder within one report, so you can still
tell findings apart. Fingerprints are recomputed from the masked keys, so they cannot be used to
guess an address. Redaction masks IP literals only: hostnames, NPM upstream names and ports remain,
so still review a report before sharing it, and prefer private channels. Baselines are written from
unmasked data, so run `edgecheck baseline` without `--redact-ips`.

## CI usage

The example at [docs/examples/github-workflow.yml](docs/examples/github-workflow.yml) is a
`workflow_dispatch` job that scans with `--redact-ips` and uploads SARIF to code scanning.
Scheduled runs are commented out by default; enable them only if you want a timer.

- **It deliberately does not write a step summary.** Step summaries, logs and artifacts of a
  public repository are world-readable, and reports contain origin IPs. Run it in a **private**
  repository only.
- **The Cloudflare token is scoped to the one step that scans**, not to the whole job.
- **Pin everything.** Replace the `<full-commit-sha>` placeholders with the full commit SHA of the
  action release you reviewed, and install edgecheck from a tag or commit
  (`...homelab-docs@<tag-or-sha>#subdirectory=edgecheck`), never from a moving branch.

GitHub code scanning for a **private** repository requires GitHub Advanced Security. Without it, use
`-f json --redact-ips -o ...` and keep the result as a private artifact.

## Ethics and scope

edgecheck is for auditing infrastructure **you own or are explicitly authorised to test**.

- Audit only domains you own. The `domains` list is a hard boundary: names outside it are dropped
  before any check runs, and the CLI accepts no arbitrary hosts or IP addresses.
- Probing is limited to what a normal visitor or a monitoring tool does: DNS lookups, a TLS
  handshake, one HTTPS and one HTTP `GET /` per host, and, only with `--ports`, short TCP connection
  attempts to five fixed management ports on your own public IPs.
- It never sends exploit payloads, never attempts logins, never brute-forces credentials and never
  tries to bypass access controls. Finding a problem is the goal; exploiting it is out of scope.
- Use `--no-probe` to rely only on API data and avoid touching hosts at all.
- Live probes only ever connect to publicly routable addresses (public or Cloudflare). If a name
  resolves to a loopback, private, link-local, multicast or other reserved address, the probe-based
  checks are skipped for it, so a hostile DNS answer cannot aim edgecheck at your internal network
  or a cloud metadata endpoint.
- Do not point edgecheck at systems you do not own. If you are unsure whether you may test a target,
  do not test it.

## Development

```bash
cd edgecheck
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
make check   # ruff, format check, mypy, pytest with coverage >= 85%
```

Tests are offline. They use fakes, `httpx.MockTransport`, `respx` and a locally generated
certificate authority, so no test needs DNS or internet access. See
[CONTRIBUTING.md](CONTRIBUTING.md) for how to add a check.

## Security

To report a vulnerability in edgecheck, see [SECURITY.md](SECURITY.md). Do not open a public issue.

## License

MIT. See [LICENSE](LICENSE).
