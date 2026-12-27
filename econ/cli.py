"""Print the cost comparison for one or more scenario files.

python -m econ.cli --scenario scenarios/l4_single_9b.json
python -m econ.cli --scenario scenarios/*.json --markdown
"""

from __future__ import annotations

import argparse
import math
from collections.abc import Sequence

from econ import model as m
from econ.scenario import Scenario, load_scenario


def money(x: float | None, digits: int = 2) -> str:
    if x is None or math.isinf(x):
        return "never" if x is None else "inf"
    if 0 < abs(x) < 0.01:
        return f"${x:.6f}"
    return f"${x:,.{digits}f}"


def count(x: float | None) -> str:
    if x is None:
        return "never"
    return f"{x:,.0f}"


def pct(x: float | None) -> str:
    return "never" if x is None else f"{x:.0%}"


def render_table(headers: Sequence[str], rows: Sequence[Sequence[str]], markdown: bool) -> str:
    if markdown:
        lines = ["| " + " | ".join(headers) + " |"]
        lines.append("|" + "|".join("---" if i == 0 else "---:" for i in range(len(headers))) + "|")
        lines += ["| " + " | ".join(r) + " |" for r in rows]
        return "\n".join(lines)
    widths = [max(len(h), *(len(r[i]) for r in rows)) for i, h in enumerate(headers)]

    def fmt(cells: Sequence[str]) -> str:
        first = cells[0].ljust(widths[0])
        rest = [c.rjust(w) for c, w in zip(cells[1:], widths[1:], strict=True)]
        return "  ".join([first, *rest])

    return "\n".join([fmt(headers), "  ".join("-" * w for w in widths), *map(fmt, rows)])


def report(sc: Scenario, markdown: bool = False) -> str:
    sh, wl = sc.self_host, sc.workload
    h = "### " if markdown else ""
    out: list[str] = []

    out.append(f"{'## ' if markdown else ''}{sc.name}")
    if sc.description:
        out.append(sc.description)
    out.append(
        f"Server: {sh.gpus_per_server} x {sc.gpu_label} at {money(sh.gpu_hourly_price, 4)}/GPU-h"
        f" = {money(m.server_hourly_cost(sh), 4)}/h; {sh.throughput_tok_s:,.0f} output tok/s"
        f" at concurrency {sh.concurrency}; utilisation {sh.utilisation:.0%};"
        f" on {sh.hours_on_per_day:g} h/day."
    )
    out.append(
        f"Request: {wl.input_tokens:,.0f} input + {wl.output_tokens:,.0f} output tokens."
        f" Scale-to-zero: {sh.wakes_per_day:g} wakes/day x ({sh.cold_start_min:g} min cold start"
        f" + {sh.idle_timeout_min:g} min idle timeout)."
    )

    out.append(f"\n{h}Unit cost")
    rows = [
        [
            f"Self-host, always-on at {sh.utilisation:.0%} busy",
            money(m.self_cost_per_m_output(sh)),
            money(m.self_cost_per_request(sh, wl)),
            "-",
        ]
    ]
    for api in sc.apis:
        rows.append(
            [
                api.name,
                money(m.api_cost_per_m_output(api, wl)),
                money(m.api_cost_per_request(api, wl)),
                pct(m.break_even_utilisation(sh, wl, api)),
            ]
        )
    out.append(
        render_table(
            ["Option", "$/1M output tok", "$/request", "Break-even utilisation"], rows, markdown
        )
    )
    out.append("API $/1M output tok includes the input-token bill, spread over output tokens.")

    out.append(f"\n{h}Monthly cost ({m.DAYS_PER_MONTH} days)")
    headers = ["Requests/day", "Busy", "Self always-on", "Self scale-to-zero"]
    headers += [a.name for a in sc.apis]
    rows = []
    for n in sc.requests_per_day:
        row = [
            count(n),
            f"{m.implied_utilisation(sh, wl, n):.0%}",
            money(m.self_monthly_cost(sh, wl, n, m.ALWAYS_ON), 0),
            money(m.self_monthly_cost(sh, wl, n, m.SCALE_TO_ZERO), 0),
        ]
        row += [money(m.api_monthly_cost(a, wl, n), 0) for a in sc.apis]
        rows.append(row)
    out.append(render_table(headers, rows, markdown))
    out.append("Busy = share of always-on server-hours doing work at that volume.")

    out.append(f"\n{h}Break-even requests/day (self-host costs no more than the API)")
    rows = [
        [
            api.name,
            count(m.break_even_requests_per_day(sh, wl, api, m.ALWAYS_ON)),
            count(m.break_even_requests_per_day(sh, wl, api, m.SCALE_TO_ZERO)),
        ]
        for api in sc.apis
    ]
    out.append(render_table(["Versus", "Always-on", "Scale-to-zero"], rows, markdown))

    out.append(f"\n{h}Sensitivity: self-hosted $/1M output tokens vs utilisation")
    headers = ["Utilisation", "Self-host"] + [a.name for a in sc.apis]
    api_per_m = [m.api_cost_per_m_output(a, wl) for a in sc.apis]
    rows = [
        [f"{u:.0%}", money(c), *(money(x) for x in api_per_m)] for u, c in m.utilisation_sweep(sh)
    ]
    out.append(render_table(headers, rows, markdown))
    # Markdown needs blank lines between blocks, or notes run into the tables.
    return ("\n\n" if markdown else "\n").join(x.strip("\n") if markdown else x for x in out)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scenario", nargs="+", required=True, help="scenario JSON file(s)")
    parser.add_argument("--markdown", action="store_true", help="print Markdown tables")
    args = parser.parse_args(argv)
    reports = [report(load_scenario(p), markdown=args.markdown) for p in args.scenario]
    print(("\n\n" if args.markdown else "\n\n" + "=" * 78 + "\n\n").join(reports))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
