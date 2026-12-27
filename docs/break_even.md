# Break-even analysis

Full output for the three example scenarios, plus charts. Regenerate everything with:

```bash
python -m econ.cli --scenario scenarios/l4_single_9b.json scenarios/h100_single_70b.json scenarios/l4x4_server_8b.json --markdown
python -m econ.plots --scenario scenarios/*.json --out docs/img
```

GPU and API prices come from public pricing pages, accessed 2026-12-27; each scenario
file lists the URLs. Server throughput, cold-start times, wakes per day and request
size are **illustrative assumptions**, not measurements. Treat the results as a worked
example of the method, and put your own benchmark numbers in before deciding anything.

## How to read the charts

**Utilisation chart.** The blue curve is what an always-on server costs per 1M output
tokens as the share of paid hours spent serving at full batch rises. Dashed lines are
the API prices. Where the curve crosses a dashed line is the break-even utilisation.

**Volume chart.** Monthly bill against requests per day, both on log scales. Always-on
is flat until one server is full, then steps up a whole server at a time. Scale-to-zero
starts at the fixed cold-start bill and rises with traffic. APIs are straight lines.

## 1 x L4, ~9B model

![Utilisation, 1 x L4](img/util_l4_single_9b.png)
![Volume, 1 x L4](img/volume_l4_single_9b.png)

## 1 x H100, 70B model (FP8)

![Utilisation, 1 x H100](img/util_h100_single_70b.png)
![Volume, 1 x H100](img/volume_h100_single_70b.png)

## 4 x L4 server, ~8B model

![Utilisation, 4 x L4](img/util_l4x4_server_8b.png)
![Volume, 4 x L4](img/volume_l4x4_server_8b.png)

## A note on the always-on staircase

Past one server's capacity, always-on cost rises in whole servers. Just after a step,
the new server is nearly idle, so the API can briefly be cheaper again even above the
first break-even point. You can see this in the 1 x L4 volume chart around 140,000
requests/day. In practice you would absorb the step with a cheaper spare GPU, a queue,
or by sending the overflow to the API.

# Full tables

## Scenario: 1 x L4 serving a ~9B model

One rented NVIDIA L4 (24 GB) serving a dense ~9B open model, compared with two hosted APIs selling the same model per token.

Server: 1 x L4 at $0.6900/GPU-h = $0.6900/h; 400 output tok/s at concurrency 16; utilisation 30%; on 24 h/day.

Request: 1,000 input + 250 output tokens. Scale-to-zero: 6 wakes/day x (3 min cold start + 10 min idle timeout).

### Unit cost

| Option | $/1M output tok | $/request | Break-even utilisation |
|---|---:|---:|---:|
| Self-host, always-on at 30% busy | $1.60 | $0.000399 | - |
| Together Qwen3.5 9B | $0.93 | $0.000233 | 52% |
| DeepInfra Qwen3.5-9B | $0.55 | $0.000138 | 87% |

API $/1M output tok includes the input-token bill, spread over output tokens.

### Monthly cost (30 days)

| Requests/day | Busy | Self always-on | Self scale-to-zero | Together Qwen3.5 9B | DeepInfra Qwen3.5-9B |
|---|---:|---:|---:|---:|---:|
| 1,000 | 1% | $497 | $31 | $7 | $4 |
| 10,000 | 7% | $497 | $63 | $70 | $41 |
| 50,000 | 36% | $497 | $207 | $349 | $206 |
| 100,000 | 72% | $497 | $386 | $698 | $412 |
| 500,000 | 90% | $1,987 | $1,824 | $3,488 | $2,062 |

Busy = share of always-on server-hours doing work at that volume.

### Break-even requests/day (self-host costs no more than the API)

| Versus | Always-on | Scale-to-zero |
|---|---:|---:|
| Together Qwen3.5 9B | 71,226 | 7,959 |
| DeepInfra Qwen3.5-9B | 120,436 | 50,654 |

### Sensitivity: self-hosted $/1M output tokens vs utilisation

| Utilisation | Self-host | Together Qwen3.5 9B | DeepInfra Qwen3.5-9B |
|---|---:|---:|---:|
| 5% | $9.58 | $0.93 | $0.55 |
| 10% | $4.79 | $0.93 | $0.55 |
| 20% | $2.40 | $0.93 | $0.55 |
| 30% | $1.60 | $0.93 | $0.55 |
| 40% | $1.20 | $0.93 | $0.55 |
| 50% | $0.96 | $0.93 | $0.55 |
| 60% | $0.80 | $0.93 | $0.55 |
| 70% | $0.68 | $0.93 | $0.55 |
| 80% | $0.60 | $0.93 | $0.55 |
| 90% | $0.53 | $0.93 | $0.55 |
| 100% | $0.48 | $0.93 | $0.55 |

## Scenario: 1 x H100 serving a 70B model (FP8)

One rented H100 80 GB serving Llama 3.3 70B quantised to FP8, compared with a hosted API selling the same model per token.

Server: 1 x H100 PCIe at $2.8900/GPU-h = $2.8900/h; 1,000 output tok/s at concurrency 32; utilisation 30%; on 24 h/day.

Request: 1,000 input + 250 output tokens. Scale-to-zero: 6 wakes/day x (8 min cold start + 10 min idle timeout).

### Unit cost

| Option | $/1M output tok | $/request | Break-even utilisation |
|---|---:|---:|---:|
| Self-host, always-on at 30% busy | $2.68 | $0.000669 | - |
| DeepInfra Llama 3.3 70B Turbo | $0.72 | $0.000180 | never |

API $/1M output tok includes the input-token bill, spread over output tokens.

### Monthly cost (30 days)

| Requests/day | Busy | Self always-on | Self scale-to-zero | DeepInfra Llama 3.3 70B Turbo |
|---|---:|---:|---:|---:|
| 1,000 | 0% | $2,081 | $162 | $5 |
| 10,000 | 3% | $2,081 | $216 | $54 |
| 50,000 | 14% | $2,081 | $457 | $270 |
| 100,000 | 29% | $2,081 | $758 | $540 |
| 500,000 | 72% | $4,162 | $3,166 | $2,700 |

Busy = share of always-on server-hours doing work at that volume.

### Break-even requests/day (self-host costs no more than the API)

| Versus | Always-on | Scale-to-zero |
|---|---:|---:|
| DeepInfra Llama 3.3 70B Turbo | never | never |

### Sensitivity: self-hosted $/1M output tokens vs utilisation

| Utilisation | Self-host | DeepInfra Llama 3.3 70B Turbo |
|---|---:|---:|
| 5% | $16.06 | $0.72 |
| 10% | $8.03 | $0.72 |
| 20% | $4.01 | $0.72 |
| 30% | $2.68 | $0.72 |
| 40% | $2.01 | $0.72 |
| 50% | $1.61 | $0.72 |
| 60% | $1.34 | $0.72 |
| 70% | $1.15 | $0.72 |
| 80% | $1.00 | $0.72 |
| 90% | $0.89 | $0.72 |
| 100% | $0.80 | $0.72 |

## Scenario: 4 x L4 server, four replicas of an ~8B model

A Google Cloud g2-standard-48 (4 x L4) running one replica of an ~8B model per GPU, compared with hosted ~8B/9B APIs.

Server: 4 x L4 (g2-standard-48) at $1.0004/GPU-h = $4.0017/h; 1,600 output tok/s at concurrency 64; utilisation 30%; on 24 h/day.

Request: 1,000 input + 250 output tokens. Scale-to-zero: 6 wakes/day x (4 min cold start + 10 min idle timeout).

### Unit cost

| Option | $/1M output tok | $/request | Break-even utilisation |
|---|---:|---:|---:|
| Self-host, always-on at 30% busy | $2.32 | $0.000579 | - |
| Together Qwen3.5 9B | $0.93 | $0.000233 | 75% |
| DeepInfra Llama 3.1 8B Turbo | $0.12 | $0.000030 | never |

API $/1M output tok includes the input-token bill, spread over output tokens.

### Monthly cost (30 days)

| Requests/day | Busy | Self always-on | Self scale-to-zero | Together Qwen3.5 9B | DeepInfra Llama 3.1 8B Turbo |
|---|---:|---:|---:|---:|---:|
| 1,000 | 0% | $2,881 | $173 | $7 | $1 |
| 10,000 | 2% | $2,881 | $220 | $70 | $9 |
| 100,000 | 18% | $2,881 | $689 | $698 | $90 |
| 500,000 | 90% | $2,881 | $2,773 | $3,488 | $450 |
| 2,000,000 | 90% | $11,525 | $10,589 | $13,950 | $1,800 |

Busy = share of always-on server-hours doing work at that volume.

### Break-even requests/day (self-host costs no more than the API)

| Versus | Always-on | Scale-to-zero |
|---|---:|---:|
| Together Qwen3.5 9B | 413,075 | 95,251 |
| DeepInfra Llama 3.1 8B Turbo | never | never |

### Sensitivity: self-hosted $/1M output tokens vs utilisation

| Utilisation | Self-host | Together Qwen3.5 9B | DeepInfra Llama 3.1 8B Turbo |
|---|---:|---:|---:|
| 5% | $13.89 | $0.93 | $0.12 |
| 10% | $6.95 | $0.93 | $0.12 |
| 20% | $3.47 | $0.93 | $0.12 |
| 30% | $2.32 | $0.93 | $0.12 |
| 40% | $1.74 | $0.93 | $0.12 |
| 50% | $1.39 | $0.93 | $0.12 |
| 60% | $1.16 | $0.93 | $0.12 |
| 70% | $0.99 | $0.93 | $0.12 |
| 80% | $0.87 | $0.93 | $0.12 |
| 90% | $0.77 | $0.93 | $0.12 |
| 100% | $0.69 | $0.93 | $0.12 |
