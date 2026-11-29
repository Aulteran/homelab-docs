from pathlib import Path

import pytest
import yaml

from edgecheck.config import STARTER_CONFIG, ConfigError, EdgecheckConfig, load_config
from edgecheck.models import Severity
from edgecheck.redact import clear_secrets, redact

FIXTURE = Path(__file__).parent / "fixtures" / "edgecheck.yaml"


@pytest.fixture(autouse=True)
def _clean() -> None:
    clear_secrets()


def write(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "c.yaml"
    p.write_text(text)
    return p


def test_load_fixture() -> None:
    cfg = load_config(FIXTURE)
    assert cfg.domains == ["example.com"]
    assert cfg.fail_on is Severity.MEDIUM
    assert cfg.sources.static.hosts[1].records[0].content == "203.0.113.10"


def test_starter_config_valid(tmp_path: Path) -> None:
    cfg = load_config(write(tmp_path, STARTER_CONFIG))
    assert cfg.domains == ["example.com"]
    assert cfg.scan.resolvers == ["1.1.1.1", "9.9.9.9"]


def test_defaults_and_fail_on_never(tmp_path: Path) -> None:
    cfg = load_config(write(tmp_path, "domains: [example.com]\nscan: {fail_on: NEVER}\n"))
    assert cfg.fail_on == "never"
    assert cfg.baseline == ".edgecheck-baseline.yaml"


def test_extra_keys_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="domainz"):
        load_config(write(tmp_path, "domains: [a.com]\ndomainz: x\n"))
    with pytest.raises(ConfigError, match=r"scan\.concurency"):
        load_config(write(tmp_path, "domains: [a.com]\nscan: {concurency: 3}\n"))


def test_bad_inputs(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "nope.yaml")
    with pytest.raises(ConfigError, match="invalid YAML"):
        load_config(write(tmp_path, "a: [unclosed"))
    with pytest.raises(ConfigError, match="mapping"):
        load_config(write(tmp_path, "- a\n"))
    with pytest.raises(ConfigError, match="domains"):
        load_config(write(tmp_path, "version: 1\n"))
    with pytest.raises(ConfigError, match="fail_on"):
        load_config(write(tmp_path, "domains: [a.com]\nscan: {fail_on: bogus}\n"))
    with pytest.raises(ConfigError, match="cannot read"):
        load_config(tmp_path)


def test_cloudflare_token_env_and_redaction(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = EdgecheckConfig(domains=["example.com"])
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    assert cfg.cloudflare_token() is None
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "cf-test-token-XXXX")
    tok = cfg.cloudflare_token()
    assert tok is not None
    assert tok.get_secret_value() == "cf-test-token-XXXX"
    assert "cf-test-token-XXXX" not in repr(tok)
    assert redact("x cf-test-token-XXXX") == "x ***"


def test_cloudflare_token_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    f = tmp_path / "tok"
    f.write_text("cf-file-token-YYYY\n")
    cfg = EdgecheckConfig.model_validate(
        {"domains": ["example.com"], "sources": {"cloudflare": {"token_file": str(f)}}}
    )
    tok = cfg.cloudflare_token()
    assert tok is not None
    assert tok.get_secret_value() == "cf-file-token-YYYY"
    missing = EdgecheckConfig.model_validate(
        {"domains": ["example.com"], "sources": {"cloudflare": {"token_file": str(tmp_path / "x")}}}
    )
    with pytest.raises(ConfigError, match="token_file"):
        missing.cloudflare_token()


def test_npm_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = EdgecheckConfig(domains=["example.com"])
    for v in ("NPM_URL", "NPM_IDENTITY", "NPM_SECRET"):
        monkeypatch.delenv(v, raising=False)
    assert cfg.npm_credentials() is None
    monkeypatch.setenv("NPM_URL", "http://192.0.2.5:81/")
    monkeypatch.setenv("NPM_IDENTITY", "admin@example.com")
    monkeypatch.setenv("NPM_SECRET", "npm-test-secret")
    creds = cfg.npm_credentials()
    assert creds is not None
    assert creds.url == "http://192.0.2.5:81"
    assert "npm-test-secret" not in repr(creds)
    assert redact("npm-test-secret") == "***"


def test_secretstr_never_serialized() -> None:
    from pydantic import BaseModel, SecretStr

    class M(BaseModel):
        s: SecretStr

    m = M(s=SecretStr("cf-test-token-XXXX"))
    assert "cf-test-token-XXXX" not in repr(m)
    assert "cf-test-token-XXXX" not in m.model_dump_json()
    cfg = EdgecheckConfig(domains=["example.com"])
    assert "cf-test-token" not in cfg.model_dump_json()


def test_effective_home_ips(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = EdgecheckConfig.model_validate(
        {"domains": ["example.com"], "policy": {"home_ips": ["203.0.113.10"]}}
    )
    monkeypatch.setenv("EDGECHECK_HOME_IPS", "198.51.100.1, 203.0.113.10,")
    assert cfg.effective_home_ips() == ["198.51.100.1", "203.0.113.10"]


def test_starter_config_is_yaml_mapping() -> None:
    assert isinstance(yaml.safe_load(STARTER_CONFIG), dict)
