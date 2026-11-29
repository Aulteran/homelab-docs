# Contributing to edgecheck

Thanks for helping. edgecheck lives in the `edgecheck/` folder of the `Aulteran/homelab-docs`
monorepo. Run every command below from `edgecheck/`, and keep changes inside that folder.

Read the [Ethics and scope](README.md#ethics-and-scope) section before proposing a new check. A check
may only observe and report on infrastructure the user owns, and must not send exploit payloads or
attempt logins.

## Development setup

```bash
cd edgecheck
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
```

Python 3.12 or newer is required. CI runs 3.12 and 3.13.

## The gate

Every commit must pass the gate. Run it from `edgecheck/`:

```bash
make check
# equivalent to:
ruff check . && ruff format --check . && mypy src && pytest --cov=edgecheck --cov-fail-under=85
```

If you change a check's ID, title, rationale, remediation or default severity, regenerate the
reference and confirm it matches:

```bash
edgecheck checks --format markdown > docs/checks.md
make docs-checks      # diffs the live output against docs/checks.md
```

`tests/test_docs.py` fails when `docs/checks.md` is stale, and when the README does not mention a
registered check ID.

Rules for tests:

- No test touches the internet. Use the fakes in `tests/fakes.py`, `httpx.MockTransport`, `respx`
  and certificates generated at run time with `trustme`.
- Never commit a real token, real IP, real report or real baseline. Use `example.com` and the
  documentation ranges (192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24).

## Adding a check

1. Pick the base class. A `HostCheck` runs once per inventory host. An `InventoryCheck` runs once for
   the whole inventory. Probe-based checks set `needs_probe = True` and read only through
   `ctx.probes`. Checks never import `httpx`, `ssl`, `socket` or `dns` directly.
2. Create the class in the right module under `src/edgecheck/checks/`, or add a new module and
   import it in `src/edgecheck/checks/__init__.py` so that it registers.
3. Set `id` (UPPER_SNAKE, unique), `title`, `severity`, `rationale` and `remediation`. The registry
   test rejects empty text. The rationale and remediation become the entry in `docs/checks.md`.
4. Use `SkipCheck("reason")` when a check cannot run, for example when a host does not resolve. A
   check that raises any other exception is reported as `error` and the scan continues.
5. Give every finding a stable `key` (an IP, header name or proxy host ID) so that baseline entries
   and fingerprints stay valid.
6. Add table-driven tests with the fakes and a fixed `now`. Cover both the pass and fail paths.
7. Regenerate `docs/checks.md` (see above) and add a CHANGELOG bullet under `## [Unreleased]`.

## Commits and branches

- Work on a new, descriptively named branch. Do not commit to `main`.
- Use Conventional Commits with the scope `edgecheck`, for example
  `feat(edgecheck): add HSTS preload check` or `docs(edgecheck): clarify NPM setup`.
- Keep each commit green. Small commits are easier to review than large ones.
- Add a CHANGELOG bullet for every user-visible change.

## Reporting bugs and security issues

Bugs go in the issue tracker of the `Aulteran/homelab-docs` repository. For anything that could
expose credentials or infrastructure, follow [SECURITY.md](SECURITY.md) instead.
