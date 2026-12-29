# On-demand, spot or a commitment?

The same server can be bought three ways. They differ in *what you pay for*, not only in
the rate. Regenerate this page's tables and chart with:

```bash
python -m econ.purchase --scenario scenarios/l4x4_server_8b.json --markdown --chart docs/img/purchase_l4x4_server_8b.png
```

Prices are Google Cloud list prices for a `g2-standard-48` (4 x L4) in us-central1,
accessed 2026-12-29 (on-demand: 2026-12-27); the URL is in the scenario file. The
commitments are resource-based committed use discounts. **The spot reclaim rate, minutes
lost, spot shortage and daily server pattern are illustrative assumptions.**

![Monthly cost by hours needed per day](img/purchase_l4x4_server_8b.png)

## Formulas

```
f          = share of needed hours with no spot capacity (bought on-demand)
lost       = reclaims/day * minutes lost per reclaim / 1440
spot $/h   = (1 - f) * P_spot / (1 - lost) + f * P_od       cost of a useful hour

monthly    = hours needed per day * $/h * 30                on-demand, spot
monthly    = 24 * P_reserved * 30                           commitment, on or off

break-even hours/day      = 24 * P_reserved / flexible $/h
pay-back months           = term * P_reserved / P_od        24/7 use
break-even reclaims/day   = (1 - P_spot / P_od) * 1440 / minutes lost
```

For a daily pattern, `best_mix` tries every number of reserved servers and buys the
remaining hours flexibly. The result follows the break-even rule: reserve the k-th server
only if it is needed for more hours a day than the break-even.

## What is not modelled

- **Spot prices move.** The provider can change them; this uses one snapshot.
- **Reclaims hurt users, not only the bill.** Dropped requests and lost capacity while a
  replacement starts are not priced. Drain on the reclaim notice and keep spare capacity.
- **Falling prices.** A 3-year commitment locks in today's rate and hardware. If cheaper
  GPUs arrive, the real pay-back is longer than shown.
- **Flexible commitments** (spend-based, not tied to a machine type) cost more than the
  resource-based ones here, and are left out.
- **Weekends.** The daily pattern repeats for all 30 days.

# Full tables

## 4 x L4 server, four replicas of an ~8B model: ways to buy the server

### Monthly cost of one server, by hours needed per day

| Option | List $/h | Useful $/h | 8 h/day | 12 h/day | 18 h/day | 24 h/day |
|---|---:|---:|---:|---:|---:|---:|
| On-demand | $4.00 | $4.00 | $960 | $1,441 | $2,161 | $2,881 |
| Spot | $2.39 | $2.59 | $621 | $931 | $1,396 | $1,862 |
| 1-year commitment | $2.52 | $2.52 | $1,815 | $1,815 | $1,815 | $1,815 |
| 3-year commitment | $1.80 | $1.80 | $1,297 | $1,297 | $1,297 | $1,297 |

### When does a commitment pay off?

| Commitment | vs On-demand | vs Spot | Paid back after (24/7, vs on-demand) |
|---|---:|---:|---:|
| 1-year commitment | 15.1 h/day | 23.4 h/day | 7.6 months |
| 3-year commitment | 10.8 h/day | 16.7 h/day | 16.2 months |

### Break-even utilisation against each API (server on 24/7)

| Option | Together Qwen3.5 9B | DeepInfra Llama 3.1 8B Turbo |
|---|---:|---:|
| On-demand | 75% | never |
| Spot | 48% | never |
| 1-year commitment | 47% | never |
| 3-year commitment | 34% | never |

### How many reclaims before spot stops being cheaper than on-demand?

| Option | Assumed reclaims/day | Paid minutes lost each | Break-even reclaims/day |
|---|---:|---:|---:|
| Spot | 2 | 10 | 58 |

### Daily pattern: 2 to 8 servers, 109 server-hours

| Fleet | Servers reserved | Monthly cost |
|---|---:|---:|
| All On-demand | 0 | $13,085 |
| All Spot | 0 | $8,455 |
| All 1-year commitment | 8 | $14,521 |
| 1-year commitment + On-demand | 2 | $10,953 |
| 1-year commitment + Spot | 2 | $8,362 |
| All 3-year commitment | 8 | $10,372 |
| 3-year commitment + On-demand | 5 | $9,244 |
| 3-year commitment + Spot | 2 | $7,325 |
