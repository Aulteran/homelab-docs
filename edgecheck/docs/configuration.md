# Configuration reference

edgecheck reads a YAML file, `edgecheck.yaml` by default. Pass another file with `-c` / `--config`.
`edgecheck init` writes a starter file with comments. Every key below is validated when the file is
loaded: an unknown key or a wrong type stops the run with exit code `2` and a message that names the
key path, so a typo never silently disables a check.

The `baseline` path is resolved against the directory that holds the config file. Other paths, such
as `token_file`, are used as given.

## Top-level keys

```yaml
version: 1
domains: [example.com]
include: ["example.com", "*.example.com"]
exclude: ["_*"]
sources: { ... }
policy: { ... }
checks: { ... }
thresholds: { ... }
scan: { ... }
baseline: .edgecheck-baseline.yaml
```

| Key | Type | Default | Meaning |
|---|---|---|---|
| `version` | `1` | `1` | Schema version. Only `1` is accepted. |
| `domains` | list of strings | required | Domains you **own**. This is a hard boundary: any name outside these domains is dropped before a check sees it. |
| `include` | list of glob patterns | `[]` | When non-empty, keep only names matching at least one pattern. `[]` keeps every name inside `domains`. Matching is case-insensitive `fnmatch` style. |
| `exclude` | list of glob patterns | `[]` | Drop names matching any pattern. `_*` skips DNS labels that start with an underscore (service records). |
| `sources` | mapping | see below | Where inventory comes from. |
| `policy` | mapping | see below | Which IP addresses count as intentional or dangerous. |
| `checks` | mapping | see below | Which checks run. |
| `thresholds` | mapping | see below | Certificate-expiry windows. |
| `scan` | mapping | see below | Concurrency, timeouts, resolvers and the default failure threshold. |
| `baseline` | path | `.edgecheck-baseline.yaml` | Accepted-risk file. See the README for the format. |

## `sources`

### `sources.cloudflare`

Reads zones and DNS records through the Cloudflare API.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `enabled` | bool | `true` | Turn the Cloudflare collector on or off. |
| `token_env` | string | `CLOUDFLARE_API_TOKEN` | Name of the environment variable that holds the API token. Read first. |
| `token_file` | path or `null` | `null` | File that holds the token, used when the variable is empty. Read at scan time; `~` is expanded. |
| `zones` | list of strings | `[]` | Zone names to read. `[]` means every zone that matches `domains`. |

The token needs `Zone:Zone:Read` and `Zone:DNS:Read`. edgecheck never prints it and never writes it
to a report.

### `sources.npm`

Reads proxy hosts and certificates from Nginx Proxy Manager.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `enabled` | bool | `false` | Turn the NPM collector on. The NPM checks run only when this is `true`. |
| `url_env` | string | `NPM_URL` | Variable that holds the NPM base URL, for example a LAN or Tailscale address. |
| `identity_env` | string | `NPM_IDENTITY` | Variable that holds the NPM user identity. |
| `secret_env` | string | `NPM_SECRET` | Variable that holds the NPM password. |
| `verify_tls` | bool | `true` | Verify NPM's TLS certificate. Set `false` only for a self-signed LAN certificate; edgecheck then warns on every run. |
| `allow_insecure_http` | bool | `false` | NPM credentials are never sent over plain `http://` to a non-local host (anything other than `localhost`, loopback, private, CGNAT/Tailscale or link-local addresses): the run fails with exit code `2`. Set `true` to override at your own risk; edgecheck then warns on every run. |

If any of the three variables is empty, the NPM collector fails with exit code `2`.

### `sources.static`

Hosts and records you declare by hand. Use this for names that are not in Cloudflare, or to state
what you expect.

```yaml
sources:
  static:
    hosts:
      - name: app.example.com
        expect_proxied: true
        records:
          - type: A
            content: 203.0.113.10
            proxied: false
```

| Key | Type | Default | Meaning |
|---|---|---|---|
| `hosts[].name` | string | required | Hostname, inside `domains`. |
| `hosts[].expect_proxied` | bool or `null` | `null` | `true` tells edgecheck the name should sit behind the Cloudflare proxy, even without a record. |
| `hosts[].records[].type` | string | required | DNS record type, such as `A`, `AAAA` or `CNAME`. |
| `hosts[].records[].content` | string | required | Record value, such as an IP address or target name. |
| `hosts[].records[].proxied` | bool or `null` | `null` | Whether the record is proxied. `null` means unknown, and a record with unknown proxy state is never flagged on its own. |

## `policy`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `allowed_public_ips` | list of IP addresses | `[]` | Public IPs you publish on purpose. `ORIGIN_EXPOSED` ignores them. |
| `home_ips` | list of IP addresses | `[]` | Your home or office public IPs. Exposing one is rated **critical**. |
| `home_ips_env` | string | `EDGECHECK_HOME_IPS` | Variable holding more home IPs, comma-separated. Merged with `home_ips`. |

Keep `home_ips` out of a public repository if the address is private to you. The environment variable
is the usual place for it in CI.

## `checks`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `enabled` | list of check IDs, or `[all]` | `[all]` | Checks to run. |
| `disabled` | list of check IDs | `[]` | Checks to skip, applied after `enabled`. |

Unknown check IDs are a configuration error. Run `edgecheck checks` to list them, and see
[checks.md](checks.md) for what each one does. Two checks are never run by default: `RISKY_PORT_OPEN`
needs `--ports`, and the NPM checks need `sources.npm.enabled: true`.

## `thresholds`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `tls_warn_days` | integer ≥ 0 | `21` | Certificates expiring sooner than this are medium. |
| `tls_fail_days` | integer ≥ 0 | `7` | Certificates expiring sooner than this are high. Also applies to NPM origin certificates. |

## `scan`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `concurrency` | integer 1 to 64 | `8` | Maximum concurrent probe operations overall. Override per run with `--concurrency`. |
| `per_host` | integer 1 to 8 | `2` | Maximum concurrent probe operations against one target: the connect IP when one is known (so several names behind one origin share the limit), otherwise the host name. |
| `timeout` | number > 0 and ≤ 60 | `8.0` | Seconds before a DNS, TLS or HTTP probe gives up. Override with `--timeout`. The port probe always uses 2 seconds. Each HTTP fetch also has an overall deadline of twice this value (minimum 5 seconds). |
| `resolvers` | list of IP addresses, or `["system"]` | `["1.1.1.1", "9.9.9.9"]` | DNS resolvers used for public resolution. Public resolvers avoid split-horizon DNS, which can hide exposure from a LAN. `["system"]` uses the operating system's resolver. |
| `fail_on` | severity or `never` | `medium` | Exit `1` when an active finding is at or above this level. Severities, lowest to highest: `info`, `low`, `medium`, `high`, `critical`. Case-insensitive. The `--fail-on` flag overrides it. |

## Environment variables

edgecheck reads these names by default. Each one can be renamed in the config.

| Variable | Used by | Purpose |
|---|---|---|
| `CLOUDFLARE_API_TOKEN` | `sources.cloudflare` | Read-only Cloudflare token. |
| `NPM_URL`, `NPM_IDENTITY`, `NPM_SECRET` | `sources.npm` | Nginx Proxy Manager connection. |
| `EDGECHECK_HOME_IPS` | `policy` | Comma-separated home IPs. |

The Cloudflare token may contain only letters, digits, `-` and `_`; a UTF-8 byte-order mark and surrounding whitespace are stripped. Anything else is rejected with a configuration error that does not echo the value.

## Full example

The repository ships a similar example at
[`docs/examples/edgecheck.yaml`](examples/edgecheck.yaml), and `edgecheck init` writes a starter file
with comments. Use the `example.com` names as placeholders and replace them with domains you own.
