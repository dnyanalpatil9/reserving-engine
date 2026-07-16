"""STEPS 5 & 6 — stress scenario and board-ready Excel report.

Stress per MVP spec: mortality x1.1, lapse x0.8 applied to the base basis.

Usage:  python scripts/run_stress_and_report.py
Writes: data/board_report.xlsx
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from reserving.excel_io import read_assumptions, read_policies
from reserving.report import write_board_workbook
from reserving.runner import ReserveAggregator, ScenarioRunner
from reserving.stress import compare_base_vs_stress, derive_stressed_assumptions

MORTALITY_STRESS = 1.10
LAPSE_STRESS = 0.80

STRESS_NOTE = (
    f"Stress: mortality x{MORTALITY_STRESS:g}, lapse x{LAPSE_STRESS:g}. Note: the net "
    "premium reserve is computed on mortality and interest only, so the lapse stress "
    "affects projected cash flows but not the reserve; the capital requirement below "
    "is driven by the mortality stress."
)


def main() -> None:
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    book = os.path.join(root, "data", "policy_book.xlsx")
    policies = read_policies(book)
    base = read_assumptions(book)

    # ---- Step 5: stressed basis, run both scenarios -----------------------
    stressed = derive_stressed_assumptions(
        base, mortality_multiplier=MORTALITY_STRESS, lapse_multiplier=LAPSE_STRESS
    )
    base_results = ScenarioRunner(base).run(policies)
    stressed_results = ScenarioRunner(stressed).run(policies)
    comparison = compare_base_vs_stress(base_results, stressed_results)

    in_scope = comparison[comparison.in_scope]
    base_total = in_scope.base_reserve.sum()
    stressed_total = in_scope.stressed_reserve.sum()
    capital = in_scope.capital_requirement.sum()

    if (in_scope.capital_requirement < 0).any():
        bad = in_scope[in_scope.capital_requirement < 0].policy_id.tolist()
        raise AssertionError(f"Negative capital under mortality-up stress (basis error?): {bad}")

    print(f"Valuation {base.effective_date} | base {base.assumption_set_id} "
          f"vs stress {stressed.assumption_set_id}")
    print(f"  Base reserve:        {base_total:15,.2f}")
    print(f"  Stressed reserve:    {stressed_total:15,.2f}")
    print(f"  CAPITAL REQUIREMENT: {capital:15,.2f}  "
          f"({capital / base_total:.1%} of base reserve)\n")

    # By-cohort comparison (also used on the Base_vs_Stress tab)
    agg_compare = (
        in_scope.groupby("start_year")
        .agg(policy_count=("policy_id", "count"), sum_assured=("sum_assured", "sum"),
             base_reserve=("base_reserve", "sum"), stressed_reserve=("stressed_reserve", "sum"),
             capital_requirement=("capital_requirement", "sum"))
        .reset_index()
    )
    print("By start-year cohort:")
    print(agg_compare.to_string(index=False, formatters={
        "sum_assured": "{:,.0f}".format, "base_reserve": "{:,.2f}".format,
        "stressed_reserve": "{:,.2f}".format, "capital_requirement": "{:,.2f}".format}))

    # ---- Step 6: board workbook -------------------------------------------
    agg = ReserveAggregator()
    strip_total = lambda df: df[df.iloc[:, 0] != "TOTAL"]  # report adds live formula totals
    agg_base = {
        "By product": strip_total(agg.by_product(base_results)),
        "By start-year cohort": strip_total(agg.by_cohort(base_results)),
        "By entry-age band": strip_total(agg.by_age_band(base_results)),
    }
    cashflows = ScenarioRunner(base).project_book(policies)

    out = os.path.join(root, "data", "board_report.xlsx")
    write_board_workbook(
        out,
        valuation_date=base.effective_date,
        base_basis=base,
        stress_basis=stressed,
        stress_note=STRESS_NOTE,
        comparison=comparison,
        agg_base=agg_base,
        agg_compare=agg_compare,
        cashflows=cashflows,
    )
    print(f"\nWrote {out} "
          f"({len(cashflows)} cash-flow rows across {cashflows.policy_id.nunique()} policies)")


if __name__ == "__main__":
    main()
