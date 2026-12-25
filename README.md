# MPLAD-SHIELD: risk scoring and review priority for MPLADS works

[![Tests](https://github.com/abhilashstack-00/MPLAD-SHIELD/actions/workflows/tests.yml/badge.svg)](https://github.com/abhilashstack-00/MPLAD-SHIELD/actions/workflows/tests.yml)

MPLAD-SHIELD reads the official MPLADS exports, matches each sanctioned work with its completion and payment records, and ranks the works by how unusual they look next to similar works. The result is a list that tells a human reviewer which works to check first.

The tool only points at patterns that look unusual. Every decision about a work stays with the people reviewing it.

**Live demo:** https://mplad-shield-v8.netlify.app (20,187 real works, data as of 24 September 2026)

Built for Smart India Hackathon 2026 (problem statement 26102) by team Vigilantes.

![The dashboard's overview page: 20,187 works read, 5,072 flagged for review, and how they split into high, medium and low priority](docs/overview.webp)

---

## Two data modes: check which one you're looking at

The repo can run on real data or on a synthetic benchmark, and mixing the two up is the worst mistake you can make with it. That's why the dashboard shows the mode in a banner on every page, and every payload carries it in `meta.data_mode`.

| | Real data | Synthetic benchmark |
|---|---|---|
| Command | `build_data.py` then `score_works.py` | `run.py` |
| Output | `outputs/` | `outputs/synthetic_benchmark/` |
| `meta.data_mode` | `official_export` | `synthetic_benchmark` |
| Records | 20,187 works from the supplied exports | 1,200 generated works |
| Purpose | Screening real works for review | Measuring detector precision and recall |

The synthetic mode exists for one reason. Real MPLADS data has no fraud labels, so there's no way to measure precision and recall on it. The benchmark plants known irregularities, so the detectors can be scored against a known answer. Its numbers describe how the detectors behave, not how they'd do in the real world.

To check which mode a payload is in:

```bash
python -c "import json; print(json.load(open('outputs/scored.json'))['meta']['data_mode'])"
```

---

## Quick start with real MPLADS data

Put the five exports in `data/raw/`. They all need to come from the **same House**, and ideally from the same download session, so the totals add up:

- `Works_Sanctioned.xlsx`
- `Works_Completed.xlsx`
- `Expenditure_on_Completed_and_On-going_Works_as_on_Date.xlsx`
- `Works_Recommended.xlsx`
- `Allocated_Limit_for_Honble_MPs.xlsx`

The allocation export has to match the works exports. A Lok Sabha allocation file won't join a Rajya Sabha works register, because the two are about different MPs. The pipeline notices this and reports it instead of forcing the join.

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python build_data.py          # ingest and reconcile  -> data/interim/
python score_works.py         # score                 -> outputs/
python -m pytest tests/ -q    # 108 tests

cd web
npm install
npm run sync                  # copies both payloads into web/public/
npm run dev                   # http://localhost:5173
```

`openpyxl` can't read these exports because their stylesheet is broken, so ingestion uses `python-calamine`. You need it installed; there's no fallback.

---

## What the pipeline does

```
Works_Sanctioned.xlsx ─┐
Works_Completed.xlsx   ├─> ingest ─> validate ─> unified work-level table
Expenditure.xlsx       ┘            (quarantine)         │
Allocated_Limit.xlsx ──> MP-level context only           v
                                                    risk engine
                                                         │
                                          scored.json + work_details.json
                                                         │
                                                    React dashboard
```

**Everything hangs off the sanctioned works.** Each sanctioned work appears exactly once. The expenditure file is one row per payment (17,000 payments across 10,072 works, and one work has 121 of them), so it's added up to one row per work *before* the join. Joining it directly would repeat each work once per payment and inflate every figure after it. An assertion stops the run if the row count changes.

**Matching is exact.** Work IDs like `WS/MP187/2023-2024/1199` sit inside the `Work` column of the sanctioned and completed exports, and in their own column in the expenditure export. On the supplied data, 100.0% of completed works and 100.0% of expenditure works match a sanctioned work, with no duplicates and no unmatched records.

**Nothing gets dropped without a record.** Four Grand Total rows were set aside, each logged with its source file and original row number, and they're listed on the Data Quality page.

---

## The six detectors

| Indicator | What it checks | Max points alone |
|---|---|---|
| Cost deviation | Sanctioned amount against the peer median, in log space, using MAD | 55 |
| Timeline | Duration against the peer group's own median; recommendation-to-sanction lag | 30 |
| Expenditure consistency | Shortfall on completed works, missing payment records, fragmentation | 50 |
| Similarity | Character n-gram TF-IDF within a district | 45 |
| Compliance | Deterministic rules, weighted by tier | 60 |
| Multivariate | Isolation Forest + DBSCAN over scale-free features | 30 |

**A detector never runs on a field that isn't there.** It reports `skipped` and names the missing field. A skipped detector isn't the same as a score of zero, and the Detectors page shows exactly what ran and what didn't.

**Peer groups fall back in steps.** The order is `work_type + state`, then `work_type`, then `category + state`, then `state`, and the first group with at least 8 works is used. This matters because the scheme's own `Work category` field is "Normal/Others" for 97.3% of works, so grouping by it would compare a road with a classroom. The 96 work types in the expenditure export are a much better match, and every work shows which peer level it was compared at.

**Bulk orders are compared per item.** Some sanctions cover many items, like 69 mast lights under one work ID. Compared whole against single lights, that order looks 91 times too costly. The engine reads the number from the description, or from a written unit price that divides the amount exactly, and compares the cost of one item instead: 1.3 times the median. 257 works are compared this way. Another 211 only say something like "as per attached list", so the whole amount is compared and the work's page says so.

**How the scores combine.** The indicators are treated as independent evidence (a noisy-OR) instead of a weighted average, so a work that's extreme on one indicator isn't watered down by five normal ones. It's computed in log space, which makes the final score *exactly* the sum of the indicator points, and the dashboard checks this when it loads.

---

## The delay forecast

The Delay forecast page answers one question about every open work sanctioned in the last 180 days: will it still be open at the 180-day mark? That's about half of the one year in which the scheme generally expects a work to be finished.

**How it works.** Every past work is cut into 30-day months, and each month asks whether the work finished in it. Each district, state and work type gets a pace: works finished, divided by the works that would have finished at the usual rate. A logistic regression turns those paces into a chance of finishing in each month that's left.

**How good it is.** The model was taken back to six past dates and given only what was known on each day. Take one work that stayed open and one that finished: it gave the higher chance to the right one 72% of the time (66% to 77% by date). Guessing by age or by state alone gets 65%, and on the two oldest dates one of those guesses did better than the model. The dashboard shows all of this next to the forecast.

**What it isn't.** It never changes a risk score. The MP isn't an input. A slow pace can also mean that completions aren't being entered in the portal.

---

## Risk versus confidence

These answer different questions, so they're never merged into one number.

**Risk indicator (0 to 100):** how unusual the work looks under the configured detectors. It isn't a probability of fraud and it isn't a legal finding.

**Confidence:** how far you can rely on that risk number. It depends on how complete the record is, how many detectors could run, and most of all how strong the peer group is. A work that could only be compared at the broad category level gets lower confidence than one compared with its own work type, and the work's page says why in plain words.

A high risk score with low confidence means "check the record first", not "go and inspect the work".

---

## Limitations

1. **There are no fraud labels for real MPLADS data**, so precision and recall can't be measured on it. Any such figure in this repo comes from the synthetic benchmark and only describes the detectors.
2. **None of the rule thresholds are quoted from an MPLADS guideline document.** Each one is tagged `configurable`, `heuristic`, `financial_consistency` or `data_quality`, and weighted by that tag. The ₹1 crore limit for a single work is a prototype value. The 2023 guidelines set ₹1 crore as the limit for one society or trust over an MP's term (para 6.2.6.2), not for a single work, so it has to be confirmed before any real use.
3. **Two rules can't run at all** on the supplied exports (inadmissible category and cost revision), because no field supports them. They report `not_evaluated`, never "passed".
4. **`district` is worked out** from the IDA text. What it means still needs confirming, so the original IDA string is always kept next to it.
5. **`Work Status` is a workflow step, not progress.** Only 919 works ever say "Work Completed", while 10,232 appear in the completed export. The completed file is the one to trust.
6. **The allocation file is cumulative** over an MP's whole tenure (about ₹15.4 crore on average), not the yearly ₹5 crore entitlement.
7. **Similar descriptions aren't confirmed duplicates.** They're shown side by side so a person can decide.
8. **The delay forecast can be wrong about any single work.** It also assumes that completions are entered on time. A one-year forecast was tried and didn't rank works reliably on past dates, so it isn't offered.
9. **There's no live government connection.** Nothing here talks to any MPLADS API.

---

## Layout

```
mplad_shield/
  ingest/        readers, normalise, validate, build_dataset, settings
  risk/          config, features, detectors, pipeline   (V2, real data)
                 quantity: items per sanction, delay: the forecast
  config.py features.py detectors.py models.py scoring.py evaluate.py
  data_gen.py    synthetic generator                     (V1, benchmark only)
build_data.py    ingest the exports
score_works.py   score them
run.py           synthetic benchmark
web/             React dashboard (13 pages)
data/raw/        put the exports here (git-ignored)
outputs/         real payload
```

## Tests

```bash
python -m pytest tests/ -q                 # 108 tests
python -m pytest tests/test_ingest.py -q   # 28: reading, parsing, matching
python -m pytest tests/test_risk.py -q     # 27: detectors, scoring, export
python -m pytest tests/test_engine.py -q   # 14: synthetic benchmark
python -m pytest tests/test_quantity.py -q # 28: items per sanction, cost per item
python -m pytest tests/test_delay.py -q    # 11: delay forecast
```

The ingestion and risk tests build small workbooks shaped like the real exports (a title row, headers on row 2, IDs inside the descriptions, a Grand Total row), so they test the parsing without needing the real data. One test runs against the real files when they're in `data/raw/` and is skipped otherwise.

The behaviour that matters is tested, not assumed: a detector missing its field reports `skipped`, never `0.0`; the score splits exactly into the points shown; a weak peer group lowers confidence; and nothing in the output claims that a work is fraud.

## More docs

- `VIVA.md`: notes for the project viva, with likely questions, the demo flow and the key numbers
- `AUDIT.md`: what's in the dataset and which detectors it supports
- `UPGRADE_PLAN.md`: what's still left to do
