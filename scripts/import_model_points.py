"""Import the 100-model-point term assurance file as the working policy book.

Usage:  python scripts/import_model_points.py [source.xlsx]
Reads:  data/source_model_points.xlsx by default
Writes: data/policy_book.xlsx  (Policies + assumption tabs + verbatim source)

The valuation basis is versioned BASE-2026-v2, effective at the source
file's valuation date (DOV = 2026-06-30). Same assumption values as v1;
the version is bumped because the effective date changed.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from datetime import date

from reserving.assumptions import make_base_assumptions
from reserving.excel_io import policies_to_frame, read_assumptions, read_policies, write_input_workbook
from reserving.model_points import read_model_points, validate_model_points


def main() -> None:
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    source_path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(root, "data", "source_model_points.xlsx")
    out_path = os.path.join(root, "data", "policy_book.xlsx")

    policies, source = read_model_points(source_path)

    # Consistency checks per the source file's own stated rules — refuse to
    # build a policy book from data that fails them.
    problems = validate_model_points(source)
    if problems:
        print("Source data FAILED validation:")
        for p in problems:
            print("  -", p)
        sys.exit(1)

    # Valuation date comes from the source file (DOV column, uniform).
    valuation_dates = source["DOV"].unique()
    assert len(valuation_dates) == 1, f"Mixed valuation dates in source: {valuation_dates}"
    valuation_date = valuation_dates[0].date()

    assumptions = make_base_assumptions(
        assumption_set_id="BASE-2026-v2",
        effective_date=valuation_date,
    )
    write_input_workbook(out_path, policies, assumptions, source_data=source)

    # Round-trip check: the workbook must read back exactly what was written.
    assert read_policies(out_path) == policies, "Policy round-trip mismatch"
    assert read_assumptions(out_path) == assumptions, "Assumption round-trip mismatch"

    df = policies_to_frame(policies)
    in_force = df[df.status == "IN_FORCE"]
    print(f"Imported {len(df)} policies from {source_path}")
    print(f"Wrote {out_path}")
    print(f"Source validation: clean. Round-trip: OK. "
          f"Basis: {assumptions.assumption_set_id} effective {assumptions.effective_date}\n")
    print(df.head(15).to_string(index=False))
    print("  ...")
    print("\nSummary:")
    print(df.status.value_counts().to_string())
    print(f"\n  entry ages:            {df.entry_age.min()}-{df.entry_age.max()}")
    print(f"  policy terms:          {df.policy_term.min()}-{df.policy_term.max()} years")
    print(f"  limited premium:       {(df.premium_term < df.policy_term).sum()} policies")
    print(f"  sex (synthetic):       {df.sex.value_counts().to_dict()}")
    print(f"  IN_FORCE sum assured:  {in_force.sum_assured.sum():,.0f}")
    print(f"  IN_FORCE annual prem:  {in_force.annual_premium.sum():,.0f}")


if __name__ == "__main__":
    main()
