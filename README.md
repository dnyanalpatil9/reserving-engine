# Reserving Engine (MVP)

Lightweight, auditable statutory-style reserving for term life insurance.
Net premium reserve method, annual time steps, Excel in / Excel out.

## Layout

```
reserving/
  models.py        Policy, AssumptionSet, ExpenseAssumption (validated dataclasses)
  assumptions.py   Base valuation basis (placeholder Gompertz mortality — swap for real table)
  sample_data.py   Reproducible synthetic policy book (fixed seed)
  model_points.py  Importer/validator for external model point files
  excel_io.py      Read/write the input workbook (policies + assumptions)
  projection.py    ProjectionEngine: PV factors, net premium, reserves,
                   year-by-year cash flows (all formulas documented inline)
  runner.py        ScenarioRunner (whole-book valuation) + ReserveAggregator
  stress.py        Derive stressed assumption sets; base-vs-stress comparison
  report.py        Board-ready Excel report writer
  service.py       One-call pipeline (load -> base + stress -> report)
  webapp.py        Local web UI (Flask) over the same engine
app.py             Launches the web UI on http://127.0.0.1:5051
scripts/
  import_model_points.py    Builds data/policy_book.xlsx from the 100-point
                            model point file (the working sample book)
  generate_sample_data.py   Alternative: 25 fully synthetic policies
                            (WARNING: overwrites policy_book.xlsx)
  validate_projection.py    Step 3 checkpoint: hand-check pack for POL0002
                            + reserve-recurrence self-test over the book
  run_valuation.py          Base valuation across the book + aggregations
  run_stress_and_report.py  Stress (mortality x1.1, lapse x0.8) and the
                            board workbook
data/
  source_model_points.xlsx  Original model point file (verbatim copy)
  policy_book.xlsx          Editable input workbook (current: 100 imported
                            model points, valuation date 2026-06-30)
  validation_POL0002.xlsx   Hand-check pack (Step 3 checkpoint)
  valuation_results.xlsx    Policy-level base valuation + summaries
  board_report.xlsx         Board-ready deliverable (Summary, Reserves,
                            Base_vs_Stress, Policy_Reserves, Policy_Cashflows)
```

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/import_model_points.py
```

## Web UI (easiest way to use it)

```bash
.venv/bin/python app.py
# then open http://127.0.0.1:5051
```

One page: book overview, set stress multipliers, Run valuation, results
tables, download the board report, upload a new model point file. The UI
and the CLI scripts share the same engine and the same input workbook
(data/policy_book.xlsx), so results are identical either way.

## Audit conventions

- **Assumption versioning**: `AssumptionSet` is immutable; any change of any
  assumption requires a new `assumption_set_id`. Every projection records the
  id it used.
- **Fail loudly**: policy and assumption validation happens at construction,
  so bad Excel edits error with the offending policy_id instead of flowing
  into a reserve.
- **No hidden precision**: assumption tables are stored at the same precision
  in Excel as used in calculation.
- All actuarial formulas are written out and commented at the point of use.

## MVP scope (deliberately excluded)

IFRS 17, Solvency II, unit-linked, sex-distinct mortality, non-flat yield
curves, monthly time steps.
