# edgecheck report

| Severity | Active findings |
| --- | ---: |
| CRITICAL | 1 |
| HIGH | 0 |
| MEDIUM | 1 |
| LOW | 1 |
| INFO | 1 |

- Hosts scanned: 3
- Checks run: 3
- Suppressed findings: 1
- Config: edgecheck.yaml
- Started: 2026-01-15T00:00:00+00:00
- edgecheck version: 0.0.0-test

## Warnings

- baseline entry expired: &lt;b&gt;x&lt;/b&gt; \| y

## Findings

### app.example.com

| Severity | Check | Finding | Remediation |
| --- | --- | --- | --- |
| LOW | BANNER\_LEAK | Server header leaks a version: nginx/1.25.3 | Fix it \| now |
| INFO | SECURITY\_HEADERS | No Content-Security-Policy header | Fix it \| now |

### media.example.com

| Severity | Check | Finding | Remediation |
| --- | --- | --- | --- |
| CRITICAL | ORIGIN\_EXPOSED | A record points at home IP 203.0.113.10 | Fix it \| now |

### old.example.com

| Severity | Check | Finding | Remediation |
| --- | --- | --- | --- |
| MEDIUM | CUSTOM\_CHECK | custom finding | Fix it \| now |

## Suppressed (accepted risk)

| Host | Severity | Check | Finding | Reason |
| --- | --- | --- | --- | --- |
| media.example.com | HIGH | ORIGIN\_EXPOSED | Accepted: bypasses proxy on purpose | Media streaming must bypass the CF proxy |

## Errors and skipped checks

| Status | Check | Host | Detail |
| --- | --- | --- | --- |
| error | HTTPS\_REDIRECT | app.example.com | boom \| &lt;b&gt; |
| skipped | TLS\_LEGACY\_PROTOCOL | app.example.com | cannot test legacy TLS locally |