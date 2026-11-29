"""Merge collector outputs into the audit inventory (enforcing the domain boundary)."""

from __future__ import annotations

from collections.abc import Iterable
from fnmatch import fnmatchcase
from typing import TYPE_CHECKING

from edgecheck.collectors.base import KEPT_RECORD_TYPES, CollectorOutput, normalize_name
from edgecheck.models import Host, Inventory

if TYPE_CHECKING:
    from edgecheck.config import EdgecheckConfig


def _within(name: str, domains: list[str]) -> bool:
    return any(name == d or name.endswith("." + d) for d in domains)


def _matches(name: str, patterns: list[str]) -> bool:
    return any(fnmatchcase(name, p.strip().lower()) for p in patterns)


def build_inventory(outputs: Iterable[CollectorOutput], cfg: EdgecheckConfig) -> Inventory:
    domains = [normalize_name(d) for d in cfg.domains]

    def keep(name: str) -> bool:
        if not name or not _within(name, domains):
            return False
        if cfg.include and not _matches(name, cfg.include):
            return False
        return not (cfg.exclude and _matches(name, cfg.exclude))

    hosts: dict[str, Host] = {}

    def host_for(name: str) -> Host:
        if name not in hosts:
            hosts[name] = Host(name=name)
        return hosts[name]

    for out in outputs:
        for rec in out.records:
            name = normalize_name(rec.name)
            if rec.type not in KEPT_RECORD_TYPES or not keep(name):
                continue
            host = host_for(name)
            if rec not in host.records:
                host.records.append(rec)
            host.sources.add(rec.source)
            if host.zone is None and rec.zone:
                host.zone = rec.zone
        for ph in out.proxy_hosts:
            for raw in ph.domain_names:
                name = normalize_name(raw)
                if not keep(name):
                    continue
                host = host_for(name)
                if all(existing.id != ph.id for existing in host.proxy_hosts):
                    host.proxy_hosts.append(ph)
                host.sources.add("npm")

    for sh in cfg.sources.static.hosts:
        name = normalize_name(sh.name)
        if not keep(name):
            continue
        host = host_for(name)
        host.sources.add("static")
        if sh.expect_proxied is not None:
            host.expect_proxied = sh.expect_proxied

    for host in hosts.values():
        host.records.sort(key=lambda r: (r.type, r.content, r.source))
        host.proxy_hosts.sort(key=lambda p: p.id)
    return Inventory(hosts=dict(sorted(hosts.items())))
