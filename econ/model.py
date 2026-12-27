"""Cost model: self-hosting an open LLM on rented GPUs vs paying per token.

Pure standard library. Every function is deterministic and side-effect free so the
maths can be tested directly.

Units used throughout:
  prices        US dollars
  time          hours, unless the name says ``_min`` (minutes) or ``_s`` (seconds)
  tokens        raw token counts; API prices are per 1,000,000 tokens
  a "month"     DAYS_PER_MONTH days
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

DAYS_PER_MONTH = 30
TOKENS_PER_PRICE_UNIT = 1_000_000

ALWAYS_ON = "always_on"
SCALE_TO_ZERO = "scale_to_zero"
IDLE_POLICIES = (ALWAYS_ON, SCALE_TO_ZERO)


@dataclass(frozen=True)
class SelfHost:
    """One rented inference server and how it is run.

    ``throughput_tok_s`` is the *aggregate* output tokens per second the whole server
    sustains at ``concurrency`` simultaneous requests, measured with the workload's
    input length (so prefill time is already inside the number).
    """

    gpu_hourly_price: float
    gpus_per_server: int
    throughput_tok_s: float
    concurrency: int = 1
    utilisation: float = 1.0
    hours_on_per_day: float = 24.0
    idle_policy: str = ALWAYS_ON
    cold_start_min: float = 0.0
    wakes_per_day: float = 0.0
    idle_timeout_min: float = 0.0

    def __post_init__(self) -> None:
        _require(self.gpu_hourly_price >= 0, "gpu_hourly_price must be >= 0")
        _require(self.gpus_per_server >= 1, "gpus_per_server must be >= 1")
        _require(self.throughput_tok_s > 0, "throughput_tok_s must be > 0")
        _require(self.concurrency >= 1, "concurrency must be >= 1")
        _require(0.0 <= self.utilisation <= 1.0, "utilisation must be between 0 and 1")
        _require(0.0 < self.hours_on_per_day <= 24.0, "hours_on_per_day must be in (0, 24]")
        _require(self.idle_policy in IDLE_POLICIES, f"idle_policy must be one of {IDLE_POLICIES}")
        _require(self.cold_start_min >= 0, "cold_start_min must be >= 0")
        _require(self.wakes_per_day >= 0, "wakes_per_day must be >= 0")
        _require(self.idle_timeout_min >= 0, "idle_timeout_min must be >= 0")


@dataclass(frozen=True)
class Workload:
    """Average shape of one request."""

    input_tokens: float
    output_tokens: float

    def __post_init__(self) -> None:
        _require(self.input_tokens >= 0, "input_tokens must be >= 0")
        _require(self.output_tokens > 0, "output_tokens must be > 0")


@dataclass(frozen=True)
class HostedAPI:
    """A pay-per-token API price (US dollars per 1M tokens)."""

    name: str
    input_per_m: float
    output_per_m: float

    def __post_init__(self) -> None:
        _require(self.input_per_m >= 0, "input_per_m must be >= 0")
        _require(self.output_per_m >= 0, "output_per_m must be >= 0")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


# ---------------------------------------------------------------------------
# Building blocks
# ---------------------------------------------------------------------------


def server_hourly_cost(sh: SelfHost) -> float:
    """C_h = GPU price per hour x GPUs per server."""
    return sh.gpu_hourly_price * sh.gpus_per_server


def output_tokens_per_hour(sh: SelfHost) -> float:
    """Tokens the server can produce in one fully busy hour."""
    return sh.throughput_tok_s * 3600.0


def requests_per_busy_hour(sh: SelfHost, wl: Workload) -> float:
    """R_h = requests one server completes in a fully busy hour."""
    return output_tokens_per_hour(sh) / wl.output_tokens


def wake_overhead_hours_per_day(sh: SelfHost) -> float:
    """Billed hours per day that do no useful work under scale-to-zero.

    Each wake pays the cold start (boot, image pull, weight load) plus the idle
    timeout the server waits before shutting down again.
    """
    return sh.wakes_per_day * (sh.cold_start_min + sh.idle_timeout_min) / 60.0


# ---------------------------------------------------------------------------
# Unit costs
# ---------------------------------------------------------------------------


def self_cost_per_m_output(sh: SelfHost, utilisation: float | None = None) -> float:
    """Self-hosted cost per 1M output tokens for an always-on server.

    cost = C_h / (throughput x 3600 x U) x 1e6

    Returns ``math.inf`` at zero utilisation: you pay for hours and produce nothing.
    """
    u = sh.utilisation if utilisation is None else utilisation
    _require(0.0 <= u <= 1.0, "utilisation must be between 0 and 1")
    if u == 0:
        return math.inf
    return server_hourly_cost(sh) / (output_tokens_per_hour(sh) * u) * TOKENS_PER_PRICE_UNIT


def self_cost_per_request(sh: SelfHost, wl: Workload, utilisation: float | None = None) -> float:
    """Self-hosted cost of one request at a given utilisation (always-on)."""
    per_m = self_cost_per_m_output(sh, utilisation)
    if math.isinf(per_m):
        return math.inf
    return per_m * wl.output_tokens / TOKENS_PER_PRICE_UNIT


def api_cost_per_request(api: HostedAPI, wl: Workload) -> float:
    """A = T_in x P_in / 1e6 + T_out x P_out / 1e6."""
    return (
        wl.input_tokens * api.input_per_m + wl.output_tokens * api.output_per_m
    ) / TOKENS_PER_PRICE_UNIT


def api_cost_per_m_output(api: HostedAPI, wl: Workload) -> float:
    """API cost per 1M *output* tokens with the input bill folded in.

    This is the number to compare with :func:`self_cost_per_m_output`, because the
    server's throughput figure already pays for prefill.
    """
    return api_cost_per_request(api, wl) / wl.output_tokens * TOKENS_PER_PRICE_UNIT


def break_even_utilisation(sh: SelfHost, wl: Workload, api: HostedAPI) -> float | None:
    """Utilisation above which an always-on server is cheaper per token than the API.

    U* = (C_h / (throughput x 3600)) / (A / T_out)

    Returns ``None`` if even 100% utilisation does not beat the API.
    """
    api_per_m = api_cost_per_m_output(api, wl)
    if api_per_m <= 0:
        return None
    u_star = self_cost_per_m_output(sh, 1.0) / api_per_m
    return u_star if u_star <= 1.0 else None


# ---------------------------------------------------------------------------
# Volume: monthly cost and break-even requests/day
# ---------------------------------------------------------------------------


def servers_needed(sh: SelfHost, wl: Workload, requests_per_day: float) -> int:
    """Servers needed to serve the daily volume inside the hours the service is on."""
    _require(requests_per_day >= 0, "requests_per_day must be >= 0")
    daily_capacity = requests_per_busy_hour(sh, wl) * sh.hours_on_per_day
    return max(1, math.ceil(requests_per_day / daily_capacity))


def self_billed_hours_per_day(
    sh: SelfHost, wl: Workload, requests_per_day: float, idle_policy: str | None = None
) -> float:
    """GPU-server hours billed per day.

    always_on:      servers x hours_on
    scale_to_zero:  busy hours + wakes x (cold start + idle timeout), capped at the
                    always-on figure (past that point you are simply always on)
    """
    policy = sh.idle_policy if idle_policy is None else idle_policy
    _require(policy in IDLE_POLICIES, f"idle_policy must be one of {IDLE_POLICIES}")
    n_servers = servers_needed(sh, wl, requests_per_day)
    always_on_hours = n_servers * sh.hours_on_per_day
    if policy == ALWAYS_ON:
        return always_on_hours
    if requests_per_day == 0:
        return 0.0
    busy = requests_per_day / requests_per_busy_hour(sh, wl)
    return min(busy + wake_overhead_hours_per_day(sh), always_on_hours)


def self_monthly_cost(
    sh: SelfHost, wl: Workload, requests_per_day: float, idle_policy: str | None = None
) -> float:
    """Monthly self-hosted bill at a given daily volume."""
    hours = self_billed_hours_per_day(sh, wl, requests_per_day, idle_policy)
    return hours * server_hourly_cost(sh) * DAYS_PER_MONTH


def api_monthly_cost(api: HostedAPI, wl: Workload, requests_per_day: float) -> float:
    """Monthly API bill at a given daily volume."""
    _require(requests_per_day >= 0, "requests_per_day must be >= 0")
    return requests_per_day * api_cost_per_request(api, wl) * DAYS_PER_MONTH


def implied_utilisation(sh: SelfHost, wl: Workload, requests_per_day: float) -> float:
    """Fraction of always-on server-hours that are busy at a given daily volume."""
    busy = requests_per_day / requests_per_busy_hour(sh, wl)
    return busy / (servers_needed(sh, wl, requests_per_day) * sh.hours_on_per_day)


def break_even_requests_per_day(
    sh: SelfHost, wl: Workload, api: HostedAPI, idle_policy: str | None = None
) -> float | None:
    """Lowest daily volume at which self-hosting costs no more than the API.

    always_on:      N* = F / A, where F = C_h x hours_on is the fixed daily bill.
                    ``None`` if a fully busy server still costs more per request
                    than the API (F / daily capacity > A).
    scale_to_zero:  N* = O / (A - m), where O = C_h x wake overhead hours is the fixed
                    daily cold-start bill and m = C_h / R_h is the marginal GPU cost
                    of one request. ``None`` if m >= A.

    Above one server's capacity the always-on cost is a staircase (whole servers),
    so cheaper-than-API is not guaranteed at every volume past N*; see the docs.
    """
    policy = sh.idle_policy if idle_policy is None else idle_policy
    _require(policy in IDLE_POLICIES, f"idle_policy must be one of {IDLE_POLICIES}")
    a = api_cost_per_request(api, wl)
    if a <= 0:
        return None
    c_h = server_hourly_cost(sh)
    if policy == ALWAYS_ON:
        fixed_daily = c_h * sh.hours_on_per_day
        daily_capacity = requests_per_busy_hour(sh, wl) * sh.hours_on_per_day
        if fixed_daily / daily_capacity > a:
            return None
        return fixed_daily / a
    marginal = c_h / requests_per_busy_hour(sh, wl)
    if marginal >= a:
        return None
    return c_h * wake_overhead_hours_per_day(sh) / (a - marginal)


# ---------------------------------------------------------------------------
# Sensitivity
# ---------------------------------------------------------------------------

DEFAULT_SWEEP = (0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0)


def utilisation_sweep(
    sh: SelfHost, utilisations: tuple[float, ...] = DEFAULT_SWEEP
) -> list[tuple[float, float]]:
    """(utilisation, self-hosted cost per 1M output tokens) for each point."""
    return [(u, self_cost_per_m_output(replace(sh, utilisation=u), u)) for u in utilisations]
