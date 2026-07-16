"""Generate the synthetic policy book workbook and verify it round-trips.

Usage:  python scripts/generate_sample_data.py
Writes: data/policy_book.xlsx
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from reserving.assumptions import make_base_assumptions
from reserving.excel_io import policies_to_frame, read_assumptions, read_policies, write_input_workbook
from reserving.sample_data import make_sample_policies


def main() -> None:
    out_dir = os.path.join(os.path.dirname(__file__), "..", "data")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.abspath(os.path.join(out_dir, "policy_book.xlsx"))

    policies = make_sample_policies()
    assumptions = make_base_assumptions()
    write_input_workbook(path, policies, assumptions)

    # Round-trip check: what we read back must equal what we wrote.
    # This proves Excel is a safe interchange format for the inputs.
    policies_back = read_policies(path)
    assert policies_back == policies, "Policy round-trip mismatch"
    assumptions_back = read_assumptions(path)
    assert assumptions_back == assumptions, "Assumption round-trip mismatch"

    df = policies_to_frame(policies)
    print(f"Wrote {path}")
    print(f"Round-trip check: OK ({len(policies_back)} policies, "
          f"assumption set {assumptions_back.assumption_set_id})\n")
    print(df.to_string(index=False))
    print("\nSummary:")
    print(f"  policies:        {len(df)}  "
          f"(IN_FORCE: {(df.status == 'IN_FORCE').sum()}, LAPSED: {(df.status == 'LAPSED').sum()})")
    print(f"  entry ages:      {df.entry_age.min()}-{df.entry_age.max()}")
    print(f"  total sum assured: {df.sum_assured.sum():,.0f}")
    print(f"  total annual premium: {df.annual_premium.sum():,.2f}")


if __name__ == "__main__":
    main()
