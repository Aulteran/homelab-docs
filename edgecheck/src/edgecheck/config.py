"""Configuration loading (edgecheck.yaml)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator

from edgecheck.models import FailOn, Severity, is_valid_hostname
from edgecheck.redact import redact, register_secret


class ConfigError(Exception):
    """A configuration problem. The message is user-friendly and already redacted."""


_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _clean_token(raw: str, origin: str) -> str:
    """Strip a BOM/whitespace from a Cloudflare token and check it looks like one.

    The value is never echoed: an invalid token may still be a real secret (for example with a
    stray character) and must not end up in an error message or traceback.
    """
    value = raw.replace("\ufeff", "").strip()
    if value and not _TOKEN_RE.fullmatch(value):
        raise ConfigError(
            f"the Cloudflare API token from {origin} contains characters that are not valid in a "
            "token (expected only letters, digits, '-' and '_'); check for stray quotes or "
            "an encoding problem"
        )
    return value


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CloudflareSource(_Strict):
    enabled: bool = True
    token_env: str = "CLOUDFLARE_API_TOKEN"  # noqa: S105
    token_file: str | None = None
    zones: list[str] = Field(default_factory=list)  # [] = zones matching domains


class NpmSource(_Strict):
    enabled: bool = False
    url_env: str = "NPM_URL"
    identity_env: str = "NPM_IDENTITY"
    secret_env: str = "NPM_SECRET"  # noqa: S105
    verify_tls: bool = True
    # NPM credentials are sent in clear text over http:// to non-local hosts; refuse unless true.
    allow_insecure_http: bool = False


class StaticRecord(_Strict):
    type: str
    content: str
    proxied: bool | None = None


class StaticHost(_Strict):
    name: str
    expect_proxied: bool | None = None
    records: list[StaticRecord] = Field(default_factory=list)


class StaticSource(_Strict):
    hosts: list[StaticHost] = Field(default_factory=list)


class Sources(_Strict):
    cloudflare: CloudflareSource = Field(default_factory=CloudflareSource)
    npm: NpmSource = Field(default_factory=NpmSource)
    static: StaticSource = Field(default_factory=StaticSource)


class Policy(_Strict):
    allowed_public_ips: list[str] = Field(default_factory=list)
    home_ips: list[str] = Field(default_factory=list)
    home_ips_env: str = "EDGECHECK_HOME_IPS"


class ChecksConfig(_Strict):
    enabled: list[str] = Field(default_factory=lambda: ["all"])
    disabled: list[str] = Field(default_factory=list)


class Thresholds(_Strict):
    tls_warn_days: int = Field(default=21, ge=0)
    tls_fail_days: int = Field(default=7, ge=0)


class ScanConfig(_Strict):
    concurrency: int = Field(default=8, ge=1, le=64)
    per_host: int = Field(default=2, ge=1, le=8)
    timeout: float = Field(default=8.0, gt=0, le=60)
    resolvers: list[str] = Field(default_factory=lambda: ["1.1.1.1", "9.9.9.9"])  # or ["system"]
    fail_on: Severity | Literal["never"] = Severity.MEDIUM

    @field_validator("fail_on", mode="before")
    @classmethod
    def _lower_fail_on(cls, v: object) -> object:
        return v.strip().lower() if isinstance(v, str) else v


@dataclass(frozen=True)
class NpmCredentials:
    url: str
    identity: SecretStr
    secret: SecretStr


class EdgecheckConfig(_Strict):
    version: Literal[1] = 1
    domains: list[str]
    include: list[str] = Field(default_factory=list)
    exclude: list[str] = Field(default_factory=list)
    sources: Sources = Field(default_factory=Sources)
    policy: Policy = Field(default_factory=Policy)
    checks: ChecksConfig = Field(default_factory=ChecksConfig)
    thresholds: Thresholds = Field(default_factory=Thresholds)
    scan: ScanConfig = Field(default_factory=ScanConfig)
    baseline: str = ".edgecheck-baseline.yaml"

    @field_validator("domains", mode="after")
    @classmethod
    def _valid_domains(cls, v: list[str]) -> list[str]:
        for domain in v:
            if not is_valid_hostname(domain.strip().lower().rstrip(".")) or domain.startswith("*"):
                raise ValueError("domains must be plain DNS names such as example.com")
        return v

    @property
    def fail_on(self) -> FailOn:
        return self.scan.fail_on

    def cloudflare_token(self) -> SecretStr | None:
        """Read the Cloudflare token lazily (env var first, then token_file)."""
        src = self.sources.cloudflare
        value = _clean_token(os.environ.get(src.token_env, ""), f"${src.token_env}")
        if not value and src.token_file:
            try:
                raw = Path(src.token_file).expanduser().read_text(encoding="utf-8")
            except OSError as exc:
                raise ConfigError(
                    f"cannot read Cloudflare token_file {src.token_file!r}: {exc.strerror}"
                ) from exc
            except UnicodeDecodeError:
                raise ConfigError(
                    f"Cloudflare token_file {src.token_file!r} is not valid UTF-8 text"
                ) from None
            value = _clean_token(raw, f"token_file {src.token_file!r}")
        if not value:
            return None
        register_secret(value)
        return SecretStr(value)

    def npm_credentials(self) -> NpmCredentials | None:
        """Read NPM URL and credentials lazily from env vars; None if any is missing."""
        src = self.sources.npm
        url = os.environ.get(src.url_env, "").strip()
        identity = os.environ.get(src.identity_env, "").strip()
        secret = os.environ.get(src.secret_env, "").strip()
        if not (url and identity and secret):
            return None
        register_secret(identity)
        register_secret(secret)
        return NpmCredentials(
            url=url.rstrip("/"), identity=SecretStr(identity), secret=SecretStr(secret)
        )

    def effective_home_ips(self) -> list[str]:
        """policy.home_ips plus the comma-separated list in the policy.home_ips_env variable."""
        ips = list(self.policy.home_ips)
        raw = os.environ.get(self.policy.home_ips_env, "")
        ips.extend(p.strip() for p in raw.split(",") if p.strip())
        return sorted(set(ips))


def load_config(path: str | Path) -> EdgecheckConfig:
    """Load and validate a config file; raises ConfigError with a friendly message."""
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError(
            f"config file not found: {p} (run `edgecheck init` to create one)"
        ) from None
    except OSError as exc:
        raise ConfigError(f"cannot read config file {p}: {exc.strerror}") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(redact(f"invalid YAML in {p}: {exc}")) from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{p}: top level must be a mapping")
    try:
        return EdgecheckConfig.model_validate(data)
    except ValidationError as exc:
        lines = []
        for err in exc.errors(include_input=False, include_url=False):
            loc = ".".join(str(x) for x in err["loc"]) or "<root>"
            lines.append(f"  {loc}: {err['msg']}")
        raise ConfigError(redact(f"invalid config {p}:\n" + "\n".join(lines))) from exc


STARTER_CONFIG = """\
# edgecheck configuration. See docs/configuration.md for every option.
version: 1

# Domains you OWN. Only names inside these domains are ever audited.
domains:
  - example.com

include: ["example.com", "*.example.com"]
exclude: ["_*"]

sources:
  cloudflare:
    enabled: true
    token_env: CLOUDFLARE_API_TOKEN   # needs Zone:Zone:Read + Zone:DNS:Read
    token_file: null
    zones: []                         # [] = zones matching `domains`
  npm:
    enabled: false
    url_env: NPM_URL
    identity_env: NPM_IDENTITY
    secret_env: NPM_SECRET
    verify_tls: true
    allow_insecure_http: false        # true permits http:// to a non-local NPM (not advised)
  static:
    hosts: []
    # - name: app.example.com
    #   expect_proxied: true
    #   records: []

policy:
  allowed_public_ips: []              # public IPs you intentionally publish
  home_ips: []                        # your home IP(s): exposure is rated critical
  home_ips_env: EDGECHECK_HOME_IPS

checks:
  enabled: [all]
  disabled: []

thresholds:
  tls_warn_days: 21
  tls_fail_days: 7

scan:
  concurrency: 8
  per_host: 2
  timeout: 8.0
  resolvers: ["1.1.1.1", "9.9.9.9"]   # or ["system"]
  fail_on: medium                     # info|low|medium|high|critical|never

baseline: .edgecheck-baseline.yaml
"""
