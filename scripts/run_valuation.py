"""STEP 4 — run the base valuation across the whole policy book.

Usage:  python scripts/run_valuation.py
Writes: data/valuation_results.xlsx (policy-level results + summaries)
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pandas as pd

from reserving.excel_io import _autosize_and_style, read_assumptions, read_policies
from reserving.runner import ReserveAggregator, ScenarioRunner


def main() -> None:
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    book = os.path.join(root, "data", "policy_book.xlsx")
    policies = read_policies(book)
    assumptions = read_assumptions(book)

    runner = ScenarioRunner(assumptions)
    results = runner.run(policies)
    agg = ReserveAggregator()

    # Reconciliation: every policy in the book appears exactly once.
    assert len(results) == len(policies), "Result rows != book size"
    in_scope = results[results.in_scope]

    print(f"Valuation at {assumptions.effective_date} on basis {assumptions.assumption_set_id}")
    print(f"  book: {len(results)} policies | valued (IN_FORCE): {len(in_scope)} | "
          f"excluded: {(~results.in_scope).sum()} "
          f"({results[~results.in_scope].status.value_counts().to_dict()})")
    expired = results[results.expired_cover]
    if len(expired):
        print(f"  DATA FLAG — IN_FORCE but cover expired (zero reserve): "
              f"{expired.policy_id.tolist()}")
    print(f"\n  TOTAL RESERVE: {in_scope.reserve_per_policy.sum():,.2f}\n")

    print("Largest 10 policy reserves:")
    cols = ["policy_id", "entry_age", "start_date", "policy_term", "duration_at_valuation",
            "sum_assured", "net_premium", "reserve_per_policy"]
    top = in_scope.nlargest(10, "reserve_per_policy")[cols]
    print(top.to_string(index=False,
                        formatters={"duration_at_valuation": "{:.2f}".format,
                                    "sum_assured": "{:,.0f}".format,
                                    "net_premium": "{:,.0f}".format,
                                    "reserve_per_policy": "{:,.2f}".format}))

    fmt = {"sum_assured": "{:,.0f}".format, "annual_premium": "{:,.0f}".format,
           "total_reserve": "{:,.2f}".format}
    print("\nBy product:");      print(agg.by_product(results).to_string(index=False, formatters=fmt))
    print("\nBy start-year cohort:"); print(agg.by_cohort(results).to_string(index=False, formatters=fmt))
    print("\nBy entry-age band:");    print(agg.by_age_band(results).to_string(index=False, formatters=fmt))

    out = os.path.join(root, "data", "valuation_results.xlsx")
    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        results.to_excel(writer, sheet_name="Policy_Results", index=False)
        agg.by_product(results).to_excel(writer, sheet_name="By_Product", index=False)
        agg.by_cohort(results).to_excel(writer, sheet_name="By_Cohort", index=False)
        agg.by_age_band(results).to_excel(writer, sheet_name="By_Age_Band", index=False)
        for sheet in writer.sheets.values():
            _autosize_and_style(sheet)
    print(f"\nWrote {out}")


if __name__ == "__main__":
    main()
