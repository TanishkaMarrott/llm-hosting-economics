"""Load a scenario file (JSON) into model objects."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from econ.model import HostedAPI, SelfHost, Workload


@dataclass(frozen=True)
class Scenario:
    name: str
    description: str
    self_host: SelfHost
    workload: Workload
    apis: tuple[HostedAPI, ...]
    requests_per_day: tuple[float, ...]
    gpu_label: str = "GPU"
    sources: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    # Optional, used by econ.purchase only.
    purchase_options: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    servers_by_hour: tuple[int, ...] = field(default_factory=tuple)


def _strip_notes(d: dict[str, Any]) -> dict[str, Any]:
    """Drop documentation keys (anything starting with '_') before building objects."""
    return {k: v for k, v in d.items() if not k.startswith("_")}


def scenario_from_dict(data: dict[str, Any]) -> Scenario:
    sh = _strip_notes(data["self_host"])
    gpu_label = sh.pop("gpu_label", "GPU")
    return Scenario(
        name=data["name"],
        description=data.get("description", ""),
        self_host=SelfHost(**sh),
        workload=Workload(**_strip_notes(data["workload"])),
        apis=tuple(HostedAPI(**_strip_notes(a)) for a in data["hosted_apis"]),
        requests_per_day=tuple(data.get("requests_per_day", (1_000, 10_000, 100_000))),
        gpu_label=gpu_label,
        sources=tuple(data.get("_sources", ())),
        purchase_options=tuple(_strip_notes(o) for o in data.get("purchase_options", ())),
        servers_by_hour=tuple(data.get("servers_by_hour", ())),
    )


def load_scenario(path: str | Path) -> Scenario:
    with open(path, encoding="utf-8") as fh:
        return scenario_from_dict(json.load(fh))
