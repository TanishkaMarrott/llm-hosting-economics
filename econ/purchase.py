"""Ways to buy the same GPU server: on-demand, spot, or a 1/3-year commitment.

python -m econ.purchase --scenario scenarios/l4x4_server_8b.json
python -m econ.purchase --scenario scenarios/l4x4_server_8b.json --markdown
python -m econ.purchase --scenario scenarios/l4x4_server_8b.json --chart docs/img/purchase.png

The three differ in what you pay for, not only in the rate:

  on_demand  the hours the server is on
  reserved   every hour of the term, on or off
  spot       the hours it is on, plus hours lost to interruptions, plus on-demand
             hours while no spot capacity is available

Prices are US dollars per *server*-hour. A "month" is ``DAYS_PER_MONTH`` days.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from econ.cli import count, money, pct, render_table
from econ.model import (
    DAYS_PER_MONTH,
    TOKENS_PER_PRICE_UNIT,
    api_cost_per_m_output,
    output_tokens_per_hour,
)
from econ.scenario import Scenario, load_scenario

ON_DEMAND = "on_demand"
SPOT = "spot"
RESERVED = "reserved"
KINDS = (ON_DEMAND, SPOT, RESERVED)
HOURS_PER_DAY = 24


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


@dataclass(frozen=True)
class Option:
    """One way to buy a server.

    Spot only:
      interruptions_per_day  average reclaims per 24 hours a server runs
      lost_min               paid minutes wasted per reclaim (cold start + redone work)
      unavailable_share      share of needed hours with no spot capacity, bought
                             on-demand instead
    Reserved only:
      term_months            length of the commitment
    """

    name: str
    kind: str
    server_hourly_price: float
    term_months: int = 0
    interruptions_per_day: float = 0.0
    lost_min: float = 0.0
    unavailable_share: float = 0.0

    def __post_init__(self) -> None:
        _require(self.kind in KINDS, f"kind must be one of {KINDS}")
        _require(self.server_hourly_price > 0, "server_hourly_price must be > 0")
        _require(
            (self.term_months > 0) == (self.kind == RESERVED),
            "term_months must be > 0 for reserved options and unset for the others",
        )
        _require(self.interruptions_per_day >= 0, "interruptions_per_day must be >= 0")
        _require(self.lost_min >= 0, "lost_min must be >= 0")
        _require(0 <= self.unavailable_share <= 1, "unavailable_share must be between 0 and 1")
        _require(
            self.kind == SPOT
            or not (self.interruptions_per_day or self.lost_min or self.unavailable_share),
            "interruption settings only apply to spot options",
        )
        _require(self.lost_share < 1, "interruptions waste every paid hour; no work gets done")

    @property
    def lost_share(self) -> float:
        """Share of paid spot hours that do no useful work."""
        return self.interruptions_per_day * self.lost_min / (HOURS_PER_DAY * 60)


def useful_hour_price(opt: Option, on_demand_price: float) -> float:
    """Price of one *useful* server-hour while the server is on.

    spot = (1 - f) x P_spot / (1 - lost_share) + f x P_od,  f = unavailable_share

    For a reservation this is the list rate, which only holds if it is on 24 hours a
    day; use :func:`monthly_cost` for anything less.
    """
    if opt.kind != SPOT:
        return opt.server_hourly_price
    spot = opt.server_hourly_price / (1 - opt.lost_share)
    return (1 - opt.unavailable_share) * spot + opt.unavailable_share * on_demand_price


def monthly_cost(opt: Option, hours_per_day: float, on_demand_price: float) -> float:
    """Monthly bill for one server that is needed ``hours_per_day``."""
    _require(0 <= hours_per_day <= HOURS_PER_DAY, "hours_per_day must be between 0 and 24")
    billed = HOURS_PER_DAY if opt.kind == RESERVED else hours_per_day
    return useful_hour_price(opt, on_demand_price) * billed * DAYS_PER_MONTH


def break_even_hours_per_day(
    reserved: Option, flexible: Option, on_demand_price: float
) -> float | None:
    """Hours/day above which the reservation is cheaper. ``None`` if it never is."""
    _require(reserved.kind == RESERVED, "first option must be reserved")
    _require(flexible.kind != RESERVED, "second option must not be reserved")
    hours = (
        HOURS_PER_DAY * reserved.server_hourly_price / useful_hour_price(flexible, on_demand_price)
    )
    return hours if hours <= HOURS_PER_DAY else None


def break_even_months(reserved: Option, on_demand_price: float) -> float | None:
    """Months of 24/7 use after which the whole commitment has paid for itself.

    Stop needing the server earlier than this and on-demand would have been cheaper.
    ``None`` if the commitment costs more than on-demand for the full term.
    """
    _require(reserved.kind == RESERVED, "option must be reserved")
    months = reserved.term_months * reserved.server_hourly_price / on_demand_price
    return months if months <= reserved.term_months else None


def break_even_interruptions_per_day(spot: Option, target_price: float) -> float | None:
    """Reclaims/day at which a useful spot hour costs ``target_price``.

    Ignores ``unavailable_share``. ``None`` if spot is already dearer with no reclaims,
    or if a reclaim wastes no time (then no rate ever closes the gap).
    """
    _require(spot.kind == SPOT, "option must be spot")
    if spot.server_hourly_price > target_price or spot.lost_min == 0:
        return None
    lost_share = 1 - spot.server_hourly_price / target_price
    return lost_share * HOURS_PER_DAY * 60 / spot.lost_min


def break_even_utilisation(
    opt: Option, tokens_per_hour: float, api_per_m: float, on_demand_price: float
) -> float | None:
    """Utilisation at which a 24/7 server matches the API's $/1M output tokens."""
    if api_per_m <= 0:
        return None
    full = useful_hour_price(opt, on_demand_price) / tokens_per_hour * TOKENS_PER_PRICE_UNIT
    return full / api_per_m if full <= api_per_m else None


# ---------------------------------------------------------------------------
# Mixing: reserve the base load, buy the peak flexibly
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Mix:
    reserved_servers: int
    monthly_cost: float


def mix_cost(
    profile: Sequence[int],
    reserved: Option,
    flexible: Option,
    n_reserved: int,
    on_demand_price: float,
) -> float:
    """Monthly bill with ``n_reserved`` committed servers and ``flexible`` for the rest.

    ``profile`` is the number of servers needed in each hour of the day (24 values).
    """
    _require(len(profile) == HOURS_PER_DAY, "profile needs 24 hourly values")
    _require(all(n >= 0 for n in profile), "profile values must be >= 0")
    _require(n_reserved >= 0, "n_reserved must be >= 0")
    _require(reserved.kind == RESERVED, "reserved option must be reserved")
    _require(flexible.kind != RESERVED, "flexible option must not be reserved")
    overflow_hours = sum(max(0, n - n_reserved) for n in profile)
    daily = (
        n_reserved * HOURS_PER_DAY * reserved.server_hourly_price
        + overflow_hours * useful_hour_price(flexible, on_demand_price)
    )
    return daily * DAYS_PER_MONTH


def best_mix(
    profile: Sequence[int], reserved: Option, flexible: Option, on_demand_price: float
) -> Mix:
    """Cheapest number of servers to reserve (the fewest, on a tie)."""
    costs = [
        mix_cost(profile, reserved, flexible, k, on_demand_price)
        for k in range(max(profile, default=0) + 1)
    ]
    k = min(range(len(costs)), key=costs.__getitem__)
    return Mix(k, costs[k])


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def options_from_scenario(sc: Scenario) -> tuple[Option, ...]:
    options = tuple(Option(**o) for o in sc.purchase_options)
    _require(
        sum(o.kind == ON_DEMAND for o in options) == 1,
        "purchase_options needs exactly one on_demand option (the baseline)",
    )
    return options


def on_demand_price_of(options: Sequence[Option]) -> float:
    return next(o.server_hourly_price for o in options if o.kind == ON_DEMAND)


def report(sc: Scenario, markdown: bool = False) -> str:
    options = options_from_scenario(sc)
    od = on_demand_price_of(options)
    flexible = [o for o in options if o.kind != RESERVED]
    reserved = [o for o in options if o.kind == RESERVED]
    h = "### " if markdown else ""
    out = [f"{'## ' if markdown else ''}{sc.name}: ways to buy the server"]

    def table(title: str, headers: list[str], rows: list[list[str]]) -> None:
        if rows:
            out.append(f"{h}{title}")
            out.append(render_table(headers, rows, markdown))

    table(
        "Monthly cost of one server, by hours needed per day",
        ["Option", "List $/h", "Useful $/h", "8 h/day", "12 h/day", "18 h/day", "24 h/day"],
        [
            [
                o.name,
                money(o.server_hourly_price),
                money(useful_hour_price(o, od)),
                *(money(monthly_cost(o, hrs, od), 0) for hrs in (8, 12, 18, 24)),
            ]
            for o in options
        ],
    )

    def hours(x: float | None) -> str:
        return "never" if x is None else f"{x:.1f} h/day"

    def months(x: float | None) -> str:
        return "never" if x is None else f"{x:.1f} months"

    table(
        "When does a commitment pay off?",
        ["Commitment", *(f"vs {f.name}" for f in flexible), "Paid back after (24/7, vs on-demand)"],
        [
            [
                r.name,
                *(hours(break_even_hours_per_day(r, f, od)) for f in flexible),
                months(break_even_months(r, od)),
            ]
            for r in reserved
        ],
    )

    tokens = output_tokens_per_hour(sc.self_host)
    table(
        "Break-even utilisation against each API (server on 24/7)",
        ["Option", *(a.name for a in sc.apis)],
        [
            [
                o.name,
                *(
                    pct(
                        break_even_utilisation(o, tokens, api_cost_per_m_output(a, sc.workload), od)
                    )
                    for a in sc.apis
                ),
            ]
            for o in options
        ],
    )

    table(
        "How many reclaims before spot stops being cheaper than on-demand?",
        ["Option", "Assumed reclaims/day", "Paid minutes lost each", "Break-even reclaims/day"],
        [
            [
                o.name,
                f"{o.interruptions_per_day:g}",
                f"{o.lost_min:g}",
                count(break_even_interruptions_per_day(o, od)),
            ]
            for o in options
            if o.kind == SPOT
        ],
    )

    profile = sc.servers_by_hour
    if profile:
        rows = [
            [
                f"All {f.name}",
                "0",
                money(sum(profile) * useful_hour_price(f, od) * DAYS_PER_MONTH, 0),
            ]
            for f in flexible
        ]
        for r in reserved:
            peak = max(profile)
            rows.append(
                [f"All {r.name}", str(peak), money(mix_cost(profile, r, flexible[0], peak, od), 0)]
            )
            for f in flexible:
                mix = best_mix(profile, r, f, od)
                rows.append(
                    [f"{r.name} + {f.name}", str(mix.reserved_servers), money(mix.monthly_cost, 0)]
                )
        table(
            f"Daily pattern: {min(profile)} to {max(profile)} servers, {sum(profile)} server-hours",
            ["Fleet", "Servers reserved", "Monthly cost"],
            rows,
        )
    return "\n\n".join(out)


def chart(sc: Scenario, path: Path) -> Path:
    """Monthly cost of one server against hours needed per day. Needs matplotlib."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    options = options_from_scenario(sc)
    od = on_demand_price_of(options)
    fig, ax = plt.subplots(figsize=(7.6, 4.2))
    colours = ("#0072B2", "#D55E00", "#009E73", "#CC79A7")
    _require(len(options) <= len(colours), f"the chart supports up to {len(colours)} options")
    for o, colour in zip(options, colours, strict=False):
        ys = [monthly_cost(o, hrs, od) for hrs in (0, HOURS_PER_DAY)]
        ax.plot((0, HOURS_PER_DAY), ys, color=colour, lw=2, label=o.name)
    # Label each line at its right end, nudged up where two ends nearly touch.
    ends = sorted((monthly_cost(o, HOURS_PER_DAY, od), o.name) for o in options)
    gap, last = 0.055 * ends[-1][0], float("-inf")
    for y, name in ends:
        last = max(y, last + gap)
        ax.annotate(
            name,
            (HOURS_PER_DAY, last),
            xytext=(6, 0),
            textcoords="offset points",
            va="center",
            fontsize=8,
            color="#333333",
        )
    ax.set_xlim(0, HOURS_PER_DAY)
    ax.set_ylim(0)
    ax.set_xticks(range(0, 25, 4))
    ax.yaxis.set_major_formatter(lambda y, _: f"${y:,.0f}")
    ax.set_xlabel("Hours per day the server is needed")
    ax.set_ylabel("$ per month, one server")
    ax.set_title("A commitment is a flat bill; on-demand and spot follow use", fontsize=11)
    ax.grid(True, alpha=0.25)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scenario", required=True, help="scenario JSON with purchase_options")
    parser.add_argument("--markdown", action="store_true", help="print Markdown tables")
    parser.add_argument("--chart", type=Path, help="also draw the chart to this PNG")
    args = parser.parse_args(argv)
    sc = load_scenario(args.scenario)
    if not sc.purchase_options:
        parser.error(f"{args.scenario} has no purchase_options")
    print(report(sc, markdown=args.markdown))
    if args.chart:
        try:
            chart(sc, args.chart)
        except ImportError:
            parser.error("matplotlib is not installed; pip install matplotlib to draw the chart")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
