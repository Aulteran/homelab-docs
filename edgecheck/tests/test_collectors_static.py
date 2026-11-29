from __future__ import annotations

from edgecheck.collectors.static import StaticCollector
from tests.conftest import make_config


async def test_static_records() -> None:
    cfg = make_config(
        sources={
            "static": {
                "hosts": [
                    {
                        "name": "App.Example.com.",
                        "expect_proxied": True,
                        "records": [
                            {"type": "a", "content": "203.0.113.9"},
                            {"type": "CNAME", "content": "Target.Example.net."},
                            {"type": "TXT", "content": "x"},
                        ],
                    },
                    {"name": "empty.example.com"},
                ]
            }
        }
    )
    out = await StaticCollector(cfg).collect()
    assert [(r.name, r.type, r.content, r.proxied, r.source) for r in out.records] == [
        ("app.example.com", "A", "203.0.113.9", None, "static"),
        ("app.example.com", "CNAME", "target.example.net", None, "static"),
    ]
    assert len(out.warnings) == 1 and "TXT" in out.warnings[0]
