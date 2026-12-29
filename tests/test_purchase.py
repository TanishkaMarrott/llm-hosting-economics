from pathlib import Path

import pytest

from econ import model as m
from econ import purchase as p
from econ.scenario import load_scenario

SCENARIOS = Path(__file__).parent.parent / "scenarios"
SCENARIO = SCENARIOS / "l4x4_server_8b.json"

# Round numbers so expected values can be checked by hand.
OD_PRICE = 4.0
OD = p.Option("od", p.ON_DEMAND, OD_PRICE)
SPOT = p.Option("spot", p.SPOT, 2.0)
RES = p.Option("res", p.RESERVED, 3.0, term_months=12)


def test_on_demand_bills_only_hours_on_and_reserved_bills_all():
    assert p.monthly_cost(OD, 10, OD_PRICE) == pytest.approx(4 * 10 * 30)
    assert p.monthly_cost(RES, 10, OD_PRICE) == pytest.approx(3 * 24 * 30)
    assert p.monthly_cost(RES, 0, OD_PRICE) == pytest.approx(3 * 24 * 30)


def test_spot_price_grows_with_lost_time():
    # 6 reclaims x 60 min = 6 of 24 paid hours wasted -> $2 / 0.75
    spot = p.Option("s", p.SPOT, 2.0, interruptions_per_day=6, lost_min=60)
    assert spot.lost_share == pytest.approx(0.25)
    assert p.useful_hour_price(spot, OD_PRICE) == pytest.approx(2 / 0.75)


def test_spot_shortage_is_bought_on_demand():
    spot = p.Option("s", p.SPOT, 2.0, unavailable_share=0.25)
    assert p.useful_hour_price(spot, OD_PRICE) == pytest.approx(0.75 * 2 + 0.25 * 4)
    never = p.Option("s", p.SPOT, 2.0, unavailable_share=1)
    assert p.useful_hour_price(never, OD_PRICE) == pytest.approx(OD_PRICE)


def test_break_even_hours_makes_bills_equal():
    hours = p.break_even_hours_per_day(RES, OD, OD_PRICE)
    assert hours == pytest.approx(18)
    assert p.monthly_cost(RES, hours, OD_PRICE) == pytest.approx(
        p.monthly_cost(OD, hours, OD_PRICE)
    )
    assert p.break_even_hours_per_day(RES, SPOT, OD_PRICE) is None  # $3 all day vs $2


def test_break_even_months():
    assert p.break_even_months(RES, OD_PRICE) == pytest.approx(9)
    assert p.break_even_months(RES, 2.0) is None


def test_break_even_interruptions_makes_spot_cost_the_target():
    spot = p.Option("s", p.SPOT, 2.0, lost_min=30)
    n = p.break_even_interruptions_per_day(spot, OD_PRICE)
    assert n == pytest.approx(24)  # half of each paid day lost, 30 min at a time
    at_n = p.Option("s", p.SPOT, 2.0, interruptions_per_day=n, lost_min=30)
    assert p.useful_hour_price(at_n, OD_PRICE) == pytest.approx(OD_PRICE)
    assert p.break_even_interruptions_per_day(spot, 1.0) is None
    assert p.break_even_interruptions_per_day(SPOT, OD_PRICE) is None


def test_break_even_utilisation():
    # $4/h over 4M tokens/h = $1 per 1M when full.
    assert p.break_even_utilisation(OD, 4e6, 2.0, OD_PRICE) == pytest.approx(0.5)
    assert p.break_even_utilisation(OD, 4e6, 0.5, OD_PRICE) is None
    assert p.break_even_utilisation(OD, 4e6, 0, OD_PRICE) is None


def test_best_mix_reserves_servers_used_longer_than_break_even():
    # Break-even is 18 h/day. Server 1 runs 24 h, server 2 runs 20 h, server 3 runs 8 h.
    profile = [1] * 4 + [2] * 12 + [3] * 8
    mix = p.best_mix(profile, RES, OD, OD_PRICE)
    assert mix.reserved_servers == 2
    assert mix.monthly_cost == pytest.approx((2 * 24 * 3 + 8 * 4) * 30)


def test_best_mix_edges():
    assert p.best_mix([5] * 24, RES, OD, OD_PRICE).reserved_servers == 5
    assert p.best_mix([5] * 24, RES, SPOT, OD_PRICE).reserved_servers == 0
    assert p.best_mix([0] * 24, RES, OD, OD_PRICE) == p.Mix(0, 0)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"kind": "borrowed"},
        {"server_hourly_price": 0},
        {"kind": p.RESERVED},  # no term
        {"term_months": 12},  # on-demand with a term
        {"interruptions_per_day": 1},  # on-demand with reclaims
        {"kind": p.SPOT, "unavailable_share": 1.1},
        {"kind": p.SPOT, "interruptions_per_day": 24, "lost_min": 60},  # nothing gets done
    ],
)
def test_invalid_options_raise(kwargs):
    with pytest.raises(ValueError):
        p.Option(**{"name": "x", "kind": p.ON_DEMAND, "server_hourly_price": 1, **kwargs})


def test_invalid_mix_inputs_raise():
    with pytest.raises(ValueError):
        p.best_mix([1] * 23, RES, OD, OD_PRICE)
    with pytest.raises(ValueError):
        p.mix_cost([1] * 24, OD, OD, 1, OD_PRICE)
    with pytest.raises(ValueError):
        p.monthly_cost(OD, 25, OD_PRICE)


def test_scenario_on_demand_price_matches_the_main_model():
    sc = load_scenario(SCENARIO)
    od = p.on_demand_price_of(p.options_from_scenario(sc))
    assert od == pytest.approx(m.server_hourly_cost(sc.self_host))
    # Same break-even utilisation as the main report, computed independently.
    api = sc.apis[0]
    per_m = m.api_cost_per_m_output(api, sc.workload)
    tokens = m.output_tokens_per_hour(sc.self_host)
    opt = p.options_from_scenario(sc)[0]
    assert p.break_even_utilisation(opt, tokens, per_m, od) == pytest.approx(
        m.break_even_utilisation(sc.self_host, sc.workload, api)
    )


@pytest.mark.parametrize("flag", [[], ["--markdown"]])
def test_cli(capsys, flag):
    assert p.main(["--scenario", str(SCENARIO), *flag]) == 0
    out = capsys.readouterr().out
    for text in ("Monthly cost of one server", "commitment pay off", "reclaims", "Daily pattern"):
        assert text in out
    assert ("|---|" in out) == bool(flag)


def test_cli_rejects_scenario_without_options(capsys):
    with pytest.raises(SystemExit):
        p.main(["--scenario", str(SCENARIOS / "l4_single_9b.json")])
    assert "no purchase_options" in capsys.readouterr().err


def test_chart(tmp_path):
    pytest.importorskip("matplotlib")
    path = p.chart(load_scenario(SCENARIO), tmp_path / "c.png")
    assert path.stat().st_size > 0
