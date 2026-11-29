from datetime import UTC, datetime
from pathlib import Path

import pytest

from edgecheck.baseline import TODO_REASON, Baseline
from edgecheck.config import ConfigError
from edgecheck.models import Finding, Severity

NOW = datetime(2026, 1, 15, tzinfo=UTC)


def f(
    check: str = "ORIGIN_EXPOSED", host: str = "media.example.com", key: str = "203.0.113.10"
) -> Finding:
    return Finding(
        check_id=check, host=host, severity=Severity.HIGH, title="t", message="m", key=key
    )


def entry(*extra: str, reason: str = "ok") -> str:
    lines = ["accepted:", "  - check: ORIGIN_EXPOSED", "    host: media.example.com"]
    if not any(e.startswith("reason") for e in extra):
        lines.append(f"    reason: {reason}")
    lines.extend(f"    {e}" for e in extra)
    return "\n".join(lines) + "\n"


def load(tmp_path: Path, text: str) -> Baseline:
    p = tmp_path / "b.yaml"
    p.write_text(text)
    return Baseline.load(p)


def test_apply_suppresses_with_glob_and_key(tmp_path: Path) -> None:
    b = load(
        tmp_path,
        """
version: 1
accepted:
  - check: ORIGIN_EXPOSED
    host: "media.*"
    key: "203.0.113.10"
    reason: streaming
    expires: 2027-06-30
""",
    )
    out, warnings = b.apply([f(), f(key="203.0.113.11"), f(host="other.example.com")], NOW)
    assert [x.baselined for x in out] == [True, False, False]
    assert out[0].baseline_reason == "streaming"
    assert warnings == []


def test_omitted_key_matches_all(tmp_path: Path) -> None:
    b = load(
        tmp_path,
        "accepted:\n  - {check: ORIGIN_EXPOSED, host: media.example.com, reason: ok}\n",
    )
    out, _ = b.apply([f(key="a"), f(key="b")], NOW)
    assert all(x.baselined for x in out)


def test_expired_entry_does_not_suppress_and_warns(tmp_path: Path) -> None:
    b = load(
        tmp_path,
        entry("expires: 2026-01-14"),
    )
    out, warnings = b.apply([f()], NOW)
    assert not out[0].baselined
    assert len(warnings) == 1
    assert "expired" in warnings[0]


def test_expires_today_still_valid(tmp_path: Path) -> None:
    b = load(
        tmp_path,
        entry("expires: 2026-01-15"),
    )
    out, warnings = b.apply([f()], NOW)
    assert out[0].baselined
    assert warnings == []


def test_todo_reason_warns_but_suppresses(tmp_path: Path) -> None:
    b = load(
        tmp_path,
        entry(f"reason: '{TODO_REASON}'"),
    )
    out, warnings = b.apply([f()], NOW)
    assert out[0].baselined
    assert any("TODO" in w for w in warnings)


def test_reason_required(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="reason"):
        load(tmp_path, "accepted:\n  - {check: X, host: a, reason: ''}\n")
    with pytest.raises(ConfigError, match="reason"):
        load(tmp_path, "accepted:\n  - {check: X, host: a}\n")


def test_load_edge_cases(tmp_path: Path) -> None:
    assert Baseline.load(tmp_path / "missing.yaml").accepted == []
    assert load(tmp_path, "").accepted == []
    with pytest.raises(ConfigError, match="mapping"):
        load(tmp_path, "- a\n")
    with pytest.raises(ConfigError, match="invalid YAML"):
        load(tmp_path, "a: [")
    with pytest.raises(ConfigError, match="cannot read"):
        Baseline.load(tmp_path)


def test_merge_keeps_existing_and_round_trips(tmp_path: Path) -> None:
    b = load(
        tmp_path,
        entry("key: 203.0.113.10", "expires: 2027-06-30", reason="keep"),
    )
    added = b.merge_from([f(), f(key="203.0.113.99"), f(check="TLS_EXPIRY", key="")])
    assert added == 2
    assert b.accepted[0].reason == "keep"
    assert {e.reason for e in b.accepted[1:]} == {TODO_REASON}
    path = tmp_path / "out.yaml"
    b.write(path)
    again = Baseline.load(path)
    assert again.accepted == sorted(b.accepted, key=lambda e: (e.host, e.check, e.key or ""))
    assert any(e.key is None for e in again.accepted)
    assert again.dump() == b.dump()
