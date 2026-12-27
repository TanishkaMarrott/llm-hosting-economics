import math
from pathlib import Path

import pytest

from econ import cli
from econ import model as m
from econ.scenario import load_scenario

SCENARIOS = sorted((Path(__file__).parent.parent / "scenarios").glob("*.json"))

# Round numbers so expected values can be checked by hand.
# Server: $1/h, 1,000 tok/s -> 3.6M tokens/h. Request: 0 in / 100 out -> 36,000 req/busy-hour.
SH = m.SelfHost(gpu_hourly_price=0.5, gpus_per_server=2, throughput_tok_s=1000, utilisation=0.5)
WL = m.Workload(input_tokens=0, output_tokens=100)


def test_server_hourly_cost_multiplies_gpus():
    assert m.server_hourly_cost(SH) == pytest.approx(1.0)


def test_self_cost_per_m_output_scales_inversely_with_utilisation():
    full = m.self_cost_per_m_output(SH, 1.0)
    assert full == pytest.approx(1.0 / 3.6)  # $1 buys 3.6M tokens
    assert m.self_cost_per_m_output(SH, 0.5) == pytest.approx(2 * full)
    assert m.self_cost_per_m_output(SH) == pytest.approx(2 * full)  # uses SH.utilisation


def test_zero_utilisation_is_infinite_cost():
    assert math.isinf(m.self_cost_per_m_output(SH, 0.0))
    assert math.isinf(m.self_cost_per_request(SH, WL, 0.0))


def test_api_cost_per_request_and_per_m_output():
    api = m.HostedAPI("x", input_per_m=1.0, output_per_m=2.0)
    wl = m.Workload(input_tokens=1000, output_tokens=500)
    assert m.api_cost_per_request(api, wl) == pytest.approx(0.001 + 0.001)
    # $0.002 per 500 output tokens -> $4 per 1M output tokens
    assert m.api_cost_per_m_output(api, wl) == pytest.approx(4.0)


def test_break_even_utilisation_makes_costs_equal():
    api = m.HostedAPI("x", input_per_m=0, output_per_m=1.0)
    u = m.break_even_utilisation(SH, WL, api)
    assert u == pytest.approx(1 / 3.6)
    assert m.self_cost_per_m_output(SH, u) == pytest.approx(m.api_cost_per_m_output(api, WL))


def test_break_even_utilisation_none_when_api_is_cheaper_than_a_full_server():
    api = m.HostedAPI("x", input_per_m=0, output_per_m=0.1)
    assert m.break_even_utilisation(SH, WL, api) is None


def test_always_on_break_even_requests_per_day():
    # API $1/1M out -> $0.0001 per request. Fixed $24/day -> 240,000 req/day.
    api = m.HostedAPI("x", input_per_m=0, output_per_m=1.0)
    n = m.break_even_requests_per_day(SH, WL, api, m.ALWAYS_ON)
    assert n == pytest.approx(240_000)
    assert m.self_monthly_cost(SH, WL, n, m.ALWAYS_ON) == pytest.approx(
        m.api_monthly_cost(api, WL, n)
    )


def test_always_on_never_breaks_even_if_full_server_loses():
    api = m.HostedAPI("x", input_per_m=0, output_per_m=0.2)  # below $0.278/1M floor
    assert m.break_even_requests_per_day(SH, WL, api, m.ALWAYS_ON) is None


def test_always_on_pays_full_day_even_with_no_traffic():
    assert m.self_monthly_cost(SH, WL, 0, m.ALWAYS_ON) == pytest.approx(24 * m.DAYS_PER_MONTH)


def test_always_on_adds_servers_past_capacity():
    daily_capacity = 36_000 * 24
    assert m.servers_needed(SH, WL, daily_capacity) == 1
    assert m.servers_needed(SH, WL, daily_capacity + 1) == 2
    assert m.self_monthly_cost(SH, WL, daily_capacity + 1, m.ALWAYS_ON) == pytest.approx(
        2 * 24 * m.DAYS_PER_MONTH
    )


def test_hours_on_per_day_limits_billed_hours_and_capacity():
    sh = m.SelfHost(
        gpu_hourly_price=1, gpus_per_server=1, throughput_tok_s=1000, hours_on_per_day=8
    )
    assert m.self_monthly_cost(sh, WL, 0, m.ALWAYS_ON) == pytest.approx(8 * m.DAYS_PER_MONTH)
    assert m.servers_needed(sh, WL, 36_000 * 8 + 1) == 2


STZ = m.SelfHost(
    gpu_hourly_price=1,
    gpus_per_server=1,
    throughput_tok_s=1000,
    idle_policy=m.SCALE_TO_ZERO,
    cold_start_min=5,
    wakes_per_day=6,
    idle_timeout_min=5,
)


def test_scale_to_zero_penalty_is_wakes_times_cold_start_plus_timeout():
    assert m.wake_overhead_hours_per_day(STZ) == pytest.approx(1.0)  # 6 x 10 min
    no_penalty = m.SelfHost(
        gpu_hourly_price=1, gpus_per_server=1, throughput_tok_s=1000, idle_policy=m.SCALE_TO_ZERO
    )
    n = 36_000  # exactly one busy hour
    assert m.self_billed_hours_per_day(no_penalty, WL, n) == pytest.approx(1.0)
    assert m.self_billed_hours_per_day(STZ, WL, n) == pytest.approx(2.0)
    diff = m.self_monthly_cost(STZ, WL, n) - m.self_monthly_cost(no_penalty, WL, n)
    assert diff == pytest.approx(1.0 * m.DAYS_PER_MONTH)


def test_scale_to_zero_costs_nothing_with_no_traffic():
    assert m.self_monthly_cost(STZ, WL, 0) == 0


def test_scale_to_zero_never_bills_more_than_always_on():
    for n in (1_000, 100_000, 800_000, 2_000_000):
        assert (
            m.self_monthly_cost(STZ, WL, n, m.SCALE_TO_ZERO)
            <= m.self_monthly_cost(STZ, WL, n, m.ALWAYS_ON) + 1e-9
        )


def test_scale_to_zero_break_even_requests_per_day():
    # a = $0.0002/req, marginal m = $1 / 36,000 req, overhead O = $1/day
    api = m.HostedAPI("x", input_per_m=0, output_per_m=2.0)
    a, marginal = 0.0002, 1 / 36_000
    n = m.break_even_requests_per_day(STZ, WL, api, m.SCALE_TO_ZERO)
    assert n == pytest.approx(1.0 / (a - marginal))
    assert m.self_monthly_cost(STZ, WL, n) == pytest.approx(m.api_monthly_cost(api, WL, n))


def test_scale_to_zero_beats_always_on_at_low_volume_only():
    api = m.HostedAPI("x", input_per_m=0, output_per_m=2.0)
    stz = m.break_even_requests_per_day(STZ, WL, api, m.SCALE_TO_ZERO)
    aon = m.break_even_requests_per_day(STZ, WL, api, m.ALWAYS_ON)
    assert stz < aon
    full_day = 36_000 * 24
    assert m.self_monthly_cost(STZ, WL, full_day, m.SCALE_TO_ZERO) == pytest.approx(
        m.self_monthly_cost(STZ, WL, full_day, m.ALWAYS_ON)
    )


def test_scale_to_zero_never_breaks_even_if_marginal_cost_too_high():
    api = m.HostedAPI("x", input_per_m=0, output_per_m=0.1)
    assert m.break_even_requests_per_day(STZ, WL, api, m.SCALE_TO_ZERO) is None


def test_free_api_never_breaks_even():
    api = m.HostedAPI("free", input_per_m=0, output_per_m=0)
    assert m.break_even_requests_per_day(SH, WL, api) is None
    assert m.break_even_utilisation(SH, WL, api) is None


def test_utilisation_sweep_is_monotonic_decreasing():
    costs = [c for _, c in m.utilisation_sweep(SH)]
    assert costs == sorted(costs, reverse=True)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"utilisation": 1.5},
        {"utilisation": -0.1},
        {"throughput_tok_s": 0},
        {"gpus_per_server": 0},
        {"hours_on_per_day": 0},
        {"hours_on_per_day": 25},
        {"idle_policy": "sometimes"},
        {"cold_start_min": -1},
    ],
)
def test_invalid_self_host_inputs_raise(kwargs):
    base = {"gpu_hourly_price": 1, "gpus_per_server": 1, "throughput_tok_s": 100}
    with pytest.raises(ValueError):
        m.SelfHost(**{**base, **kwargs})


def test_invalid_workload_and_api_raise():
    with pytest.raises(ValueError):
        m.Workload(input_tokens=10, output_tokens=0)
    with pytest.raises(ValueError):
        m.HostedAPI("x", input_per_m=-1, output_per_m=1)


@pytest.mark.parametrize("path", SCENARIOS, ids=lambda p: p.stem)
def test_example_scenarios_load_and_cite_sources(path):
    sc = load_scenario(path)
    assert sc.apis
    assert sc.sources, "every scenario must cite where its prices came from"
    for src in sc.sources:
        assert src["url"].startswith("https://")
        assert src["accessed"]


def test_cli_prints_all_sections(capsys):
    assert cli.main(["--scenario", *map(str, SCENARIOS)]) == 0
    out = capsys.readouterr().out
    for heading in ("Unit cost", "Monthly cost", "Break-even requests/day", "Sensitivity"):
        assert heading in out


def test_cli_markdown(capsys):
    assert cli.main(["--scenario", str(SCENARIOS[0]), "--markdown"]) == 0
    assert "|---|" in capsys.readouterr().out
