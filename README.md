# llm-hosting-economics

When does self-hosting an open LLM on rented GPUs beat paying per token to a hosted API?

This repo is a small, tested cost model that answers that question for a given set of
inputs. It has no dependencies beyond the Python standard library (matplotlib is
optional, for charts).

## The problem

A hosted API charges per token, so the bill scales with traffic and is zero when there
is none. A rented GPU charges per hour whether it is busy or not. Self-hosting is
cheaper only when you keep the GPU busy enough, with large enough batches, that its
hourly price spread over the tokens it produces drops below the API's per-token price.

The model makes that trade-off explicit: what each option costs per token, per request
and per month, and the utilisation and daily volume at which they cross.

## The model

Inputs (per scenario file):

| Symbol | Meaning |
|---|---|
| `p_gpu`, `g` | GPU price per hour, GPUs per server |
| `S` | Server throughput: aggregate output tokens/s at the stated concurrency, measured with your input length |
| `U` | Utilisation: share of paid hours the server spends serving at that throughput |
| `H` | Hours the service is on per day (always-on bills all of them) |
| `T_in`, `T_out` | Average input and output tokens per request |
| `P_in`, `P_out` | API price per 1M input and output tokens |
| `W`, `c`, `t` | Scale-to-zero: wakes per day, cold start minutes per wake, idle timeout minutes per wake |
| `N` | Requests per day |

Derived quantities:

```
C_h  = p_gpu * g                         server cost per hour
R_h  = S * 3600 / T_out                  requests per fully busy server-hour
A    = (T_in * P_in + T_out * P_out) / 1e6   API cost per request
```

Unit cost of an always-on server at utilisation `U`:

```
self $/1M output tokens = C_h / (S * 3600 * U) * 1e6
self $/request          = C_h / (R_h * U)
API  $/1M output tokens = A / T_out * 1e6        (input bill folded in, because S already pays for prefill)
```

Break-even utilisation, where the two per-token costs are equal:

```
U* = (C_h / R_h) / A          self-hosting never wins if U* > 1
```

Monthly cost at `N` requests/day (30-day month):

```
servers         = max(1, ceil(N / (R_h * H)))
always-on       = servers * H * C_h * 30
scale-to-zero   = min(N / R_h + W * (c + t) / 60,  servers * H) * C_h * 30     (0 if N = 0)
API             = N * A * 30
```

Break-even requests/day:

```
always-on:      N* = C_h * H / A                         never if C_h / R_h > A
scale-to-zero:  N* = C_h * W * (c + t) / 60 / (A - C_h / R_h)   never if C_h / R_h >= A
```

The code is in [`econ/model.py`](econ/model.py); every formula above is a function there
with a test in [`tests/test_model.py`](tests/test_model.py).

## How to run

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,plot]"         # or just: pip install pytest ruff matplotlib

python -m econ.cli --scenario scenarios/l4_single_9b.json
python -m econ.cli --scenario scenarios/*.json --markdown    # Markdown tables
python -m econ.plots --scenario scenarios/*.json --out docs/img
python -m econ.purchase --scenario scenarios/l4x4_server_8b.json   # on-demand vs spot vs commitment
pytest -q
```

To model your own setup, copy a file in [`scenarios/`](scenarios/) and change the
numbers. Keys starting with `_` are notes and are ignored by the loader.

## Example results

Three scenarios, a chat-style request of 1,000 input and 250 output tokens, always-on
servers at 30% utilisation, scale-to-zero at 6 wakes/day.

GPU and API prices are from public pricing pages, accessed 2026-12-27 (URLs in each
scenario file). **Throughput, cold-start times, wakes/day and request size are
illustrative assumptions, not benchmarks.** Change them to your own measurements
before you rely on any of this.

| Scenario vs API | Server $/h | Self $/1M out at 30% | Self $/1M out at 100% | API $/1M out | Break-even utilisation | Break-even req/day, always-on | Break-even req/day, scale-to-zero |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 x L4, ~9B vs Together Qwen3.5 9B | $0.69 | $1.60 | $0.48 | $0.93 | 52% | 71,226 | 7,959 |
| 1 x L4, ~9B vs DeepInfra Qwen3.5-9B | $0.69 | $1.60 | $0.48 | $0.55 | 87% | 120,436 | 50,654 |
| 1 x H100 PCIe, 70B FP8 vs DeepInfra Llama 3.3 70B Turbo | $2.89 | $2.68 | $0.80 | $0.72 | never | never | never |
| 4 x L4 (GCP g2-standard-48), ~8B vs Together Qwen3.5 9B | $4.00 | $2.32 | $0.69 | $0.93 | 75% | 413,075 | 95,251 |
| 4 x L4 (GCP g2-standard-48), ~8B vs DeepInfra Llama 3.1 8B Turbo | $4.00 | $2.32 | $0.69 | $0.12 | never | never | never |

"API $/1M out" includes the input-token bill spread over output tokens, so it can be
compared directly with the self-hosted figure.

Full tables (monthly cost at several volumes, utilisation sweep) and charts are in
[`docs/break_even.md`](docs/break_even.md).

![Monthly cost vs requests/day, 1 x L4](docs/img/volume_l4_single_9b.png)

## On-demand, spot or a commitment?

[`econ/purchase.py`](econ/purchase.py) compares ways to buy the same server. On-demand
bills the hours you use, a commitment bills every hour of its term, and spot adds the
hours lost to reclaims and to capacity shortages. For the 4 x L4 server, at Google Cloud
list prices accessed 2026-12-29:

| Option | List $/h | Useful $/h | 8 h/day | 24 h/day | Break-even utilisation vs Together Qwen3.5 9B |
|---|---:|---:|---:|---:|---:|
| On-demand | $4.00 | $4.00 | $960/mo | $2,881/mo | 75% |
| Spot | $2.39 | $2.59 | $621/mo | $1,862/mo | 48% |
| 1-year commitment | $2.52 | $2.52 | $1,815/mo | $1,815/mo | 47% |
| 3-year commitment | $1.80 | $1.80 | $1,297/mo | $1,297/mo | 34% |

![Monthly cost by hours needed per day](docs/img/purchase_l4x4_server_8b.png)

- **Hours per day decide it.** Against on-demand, the 1-year commitment wins above 15.1
  hours a day and the 3-year above 10.8. Against spot, those rise to 23.4 and 16.7.
- **The 3-year term pays back after 16.2 months** of 24/7 use. If you might drop the
  model or the GPU before then, it is a bet, not a saving.
- **Reclaims barely change the spot bill.** At 10 minutes lost each, it would take 58 a
  day to reach the on-demand price. The real cost of spot is dropped requests and missing
  capacity, which this model does not price.
- **Mix them.** For an example day that swings between 2 and 8 servers, reserving 2 for
  3 years and running the peak on spot costs $7,325 a month, against $13,085 all
  on-demand.

The reclaim rate (2/day), minutes lost, spot shortage (10%) and daily pattern are
illustrative assumptions. Formulas, full tables and limits are in
[`docs/purchase_options.md`](docs/purchase_options.md). To use your own prices, add
`purchase_options` (and optionally `servers_by_hour`) to a scenario file.

## Key takeaways

1. **Utilisation dominates.** Self-hosted cost per token is proportional to `1 / U`.
   The same L4 costs $1.60 per 1M output tokens at 30% busy and $0.48 at 100%. Most of
   the self-hosting decision is really a question about how steady your traffic is.
2. **Batching is the other half of the same lever.** Cost is also proportional to
   `1 / S`, and `S` depends heavily on how many requests you batch together. A server
   benchmark at concurrency 1 and one at concurrency 32 can differ several-fold; the
   number you plug in matters more than a 20% difference in GPU price.
3. **The cheapest hosted open-model prices are hard to beat.** In these examples the
   lowest API prices sit near or below what a *fully busy* rented GPU costs ($0.12 vs
   $0.69 for an 8B model; $0.72 vs $0.80 for 70B). Providers run large shared fleets at
   high utilisation. On price alone, self-hosting wins against the more expensive APIs,
   and only with high, steady utilisation.
4. **Scale-to-zero only wins at low volume.** It removes the idle bill, so it beats
   always-on until traffic fills the day, after which the two converge. Each wake is a
   fixed tax (cold start plus idle timeout), so frequent wakes or slow cold starts (big
   weights) erode it.
5. **Where you rent matters.** The same L4 is $0.69/h on one marketplace and about
   $1.00/h as part of a bundled cloud VM. That alone moves the break-even utilisation
   against the same API from 52% to 75%.

Price is not the only reason to self-host. Data residency, latency control, custom or
fine-tuned weights and freedom from rate limits can justify it at a higher cost. Those
are outside this model.

## Limitations

- **Throughput is a single input.** Real throughput depends on model, precision,
  serving engine, context length, input/output mix and concurrency. Benchmark your own
  (for example with vLLM's serving benchmark) and use that number.
- **Utilisation is an input, not simulated.** There is no queueing model, latency
  target or traffic pattern. A latency SLO usually caps the concurrency, and so the
  throughput, you can run at.
- **Scale-to-zero is optimistic at low volume.** Busy time assumes the server runs at
  its rated throughput while awake. Sparse traffic runs closer to single-request speed,
  so treat the low-volume scale-to-zero figures as a lower bound. Wakes per day is a
  fixed input rather than derived from traffic.
- **GPU price only.** Storage, egress, load balancers, monitoring and engineering time
  are not included. For a single server, engineering time can easily outweigh the GPU.
- **Like-for-like quality is assumed.** Check that the API serves the same model at the
  same precision you would (some providers' "Turbo" variants are quantised), and that
  features such as prompt caching are priced in. Cached-input discounts make APIs
  cheaper for repeated long prompts and are not modelled.
- **List prices only.** The main report uses on-demand GPU prices; spot and commitments
  are covered separately by `econ.purchase`, for one scenario. API volume discounts are
  not modelled. Prices change often; re-check the pages cited in each scenario.

## License

MIT. See [LICENSE](LICENSE).
