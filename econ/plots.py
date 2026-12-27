"""Draw the charts in docs/img/ from the scenario files. Needs matplotlib.

python -m econ.plots --scenario scenarios/*.json --out docs/img
"""

from __future__ import annotations

import argparse
import math
from collections.abc import Sequence
from pathlib import Path

from econ import model as m
from econ.scenario import Scenario, load_scenario

# Muted, colour-blind-friendly palette (Okabe-Ito subset).
SELF_COLOURS = ("#0072B2", "#D55E00")
API_COLOURS = ("#009E73", "#CC79A7", "#E69F00", "#56B4E9")


def utilisation_chart(sc: Scenario, out: Path, slug: str) -> Path:
    import matplotlib.pyplot as plt

    sh, wl = sc.self_host, sc.workload
    us = [u / 100 for u in range(5, 101)]
    fig, ax = plt.subplots(figsize=(7, 4.2))
    ax.plot(
        [u * 100 for u in us],
        [m.self_cost_per_m_output(sh, u) for u in us],
        color=SELF_COLOURS[0],
        lw=2.2,
        label="Self-host, always-on",
    )
    for api, colour in zip(sc.apis, API_COLOURS, strict=False):
        ax.axhline(m.api_cost_per_m_output(api, wl), color=colour, lw=1.6, ls="--", label=api.name)
    ax.set_yscale("log")
    ax.set_xlabel("Utilisation (% of paid hours spent serving at full batch)")
    ax.set_ylabel("$ per 1M output tokens (log)")
    ax.set_title(sc.name, fontsize=11)
    ax.grid(True, which="both", alpha=0.25)
    ax.legend(frameon=False, fontsize=8)
    fig.tight_layout()
    path = out / f"util_{slug}.png"
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path


def volume_chart(sc: Scenario, out: Path, slug: str) -> Path:
    import matplotlib.pyplot as plt

    sh, wl = sc.self_host, sc.workload
    lo, hi = 2.0, math.log10(max(sc.requests_per_day) * 2)
    steps = 200
    volumes = [10 ** (lo + (hi - lo) * i / steps) for i in range(steps + 1)]
    fig, ax = plt.subplots(figsize=(7, 4.2))
    for policy, colour, label in (
        (m.ALWAYS_ON, SELF_COLOURS[0], "Self-host, always-on"),
        (m.SCALE_TO_ZERO, SELF_COLOURS[1], "Self-host, scale-to-zero"),
    ):
        ax.plot(
            volumes,
            [m.self_monthly_cost(sh, wl, n, policy) for n in volumes],
            color=colour,
            lw=2.2,
            label=label,
        )
    for api, colour in zip(sc.apis, API_COLOURS, strict=False):
        ax.plot(
            volumes,
            [m.api_monthly_cost(api, wl, n) for n in volumes],
            color=colour,
            lw=1.6,
            ls="--",
            label=api.name,
        )
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("Requests per day (log)")
    ax.set_ylabel("$ per month (log)")
    ax.set_title(sc.name, fontsize=11)
    ax.grid(True, which="both", alpha=0.25)
    ax.legend(frameon=False, fontsize=8)
    fig.tight_layout()
    path = out / f"volume_{slug}.png"
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scenario", nargs="+", required=True)
    parser.add_argument("--out", default="docs/img")
    args = parser.parse_args(argv)
    try:
        import matplotlib

        matplotlib.use("Agg")
    except ImportError:
        print("matplotlib is not installed; pip install matplotlib to draw charts.")
        return 1
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for p in args.scenario:
        sc = load_scenario(p)
        slug = Path(p).stem
        for path in (utilisation_chart(sc, out, slug), volume_chart(sc, out, slug)):
            print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
