"""
Excel input/output for the policy book and assumptions.

The workbook is the editable source of truth for inputs: users can inspect
and modify policies or assumption tables in Excel, and the engine reads them
back. Sheets:

    Policies           one row per policy
    Mortality_Table    age -> qx
    Lapse_Table        duration_year -> lapse_rate
    Other_Assumptions  expense / discount parameters + assumption set version
"""

from datetime import date, datetime
from typing import List

import pandas as pd
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from reserving.models import AssumptionSet, ExpenseAssumption, Policy

POLICY_COLUMNS = [
    "policy_id", "product_type", "entry_age", "sex", "sum_assured",
    "annual_premium", "start_date", "premium_term", "policy_term", "status",
]


def policies_to_frame(policies: List[Policy]) -> pd.DataFrame:
    """Policy objects -> DataFrame (column order fixed for readability)."""
    return pd.DataFrame([vars(p) for p in policies])[POLICY_COLUMNS]


def _autosize_and_style(worksheet) -> None:
    """Bold header row, freeze it, and widen columns to fit content."""
    for cell in worksheet[1]:
        cell.font = Font(bold=True)
    worksheet.freeze_panes = "A2"
    for col_idx, column in enumerate(worksheet.columns, start=1):
        width = max(len(str(c.value)) if c.value is not None else 0 for c in column)
        worksheet.column_dimensions[get_column_letter(col_idx)].width = min(width + 2, 40)


def write_input_workbook(
    path: str,
    policies: List[Policy],
    assumptions: AssumptionSet,
    source_data: "pd.DataFrame" = None,
) -> None:
    """Write the editable input workbook (policies + full assumption set).

    If `source_data` is given (e.g. an imported model point file), it is
    embedded verbatim on a Source_Model_Points sheet as the audit trail:
    the Policies sheet can always be reconciled back against the original.
    """
    policies_df = policies_to_frame(policies)

    mortality_df = pd.DataFrame(
        sorted(assumptions.mortality_table.items()), columns=["age", "qx"]
    )
    lapse_df = pd.DataFrame(
        sorted(assumptions.lapse_table.items()), columns=["duration_year", "lapse_rate"]
    )
    other_df = pd.DataFrame(
        [
            ("assumption_set_id", assumptions.assumption_set_id),
            ("effective_date", assumptions.effective_date.isoformat()),
            ("description", assumptions.description),
            ("discount_rate", assumptions.discount_rate),
            ("expense_fixed_per_policy", assumptions.expense_assumption.fixed_per_policy),
            ("expense_pct_of_premium", assumptions.expense_assumption.pct_of_premium),
        ],
        columns=["parameter", "value"],
    )

    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        policies_df.to_excel(writer, sheet_name="Policies", index=False)
        mortality_df.to_excel(writer, sheet_name="Mortality_Table", index=False)
        lapse_df.to_excel(writer, sheet_name="Lapse_Table", index=False)
        other_df.to_excel(writer, sheet_name="Other_Assumptions", index=False)
        if source_data is not None:
            source_data.to_excel(writer, sheet_name="Source_Model_Points", index=False)
        for sheet in writer.sheets.values():
            _autosize_and_style(sheet)


def read_policies(path: str) -> List[Policy]:
    """Read the Policies sheet back into validated Policy objects.

    Validation happens in Policy.__post_init__, so a bad edit in Excel fails
    loudly here with the offending policy_id — it cannot flow silently into
    a reserve figure.
    """
    df = pd.read_excel(path, sheet_name="Policies")
    policies = []
    for row in df.to_dict(orient="records"):
        start = row["start_date"]
        if isinstance(start, (datetime, pd.Timestamp)):
            start = start.date()
        policies.append(
            Policy(
                policy_id=str(row["policy_id"]),
                product_type=str(row["product_type"]),
                entry_age=int(row["entry_age"]),
                sex=str(row["sex"]),
                sum_assured=float(row["sum_assured"]),
                annual_premium=float(row["annual_premium"]),
                start_date=start,
                premium_term=int(row["premium_term"]),
                policy_term=int(row["policy_term"]),
                status=str(row["status"]),
            )
        )
    return policies


def read_assumptions(path: str) -> AssumptionSet:
    """Read the assumption sheets back into a validated AssumptionSet."""
    mortality_df = pd.read_excel(path, sheet_name="Mortality_Table")
    lapse_df = pd.read_excel(path, sheet_name="Lapse_Table")
    other = (
        pd.read_excel(path, sheet_name="Other_Assumptions")
        .set_index("parameter")["value"]
        .to_dict()
    )
    return AssumptionSet(
        assumption_set_id=str(other["assumption_set_id"]),
        effective_date=date.fromisoformat(str(other["effective_date"])),
        description=str(other.get("description", "")),
        mortality_table={int(r.age): float(r.qx) for r in mortality_df.itertuples()},
        lapse_table={int(r.duration_year): float(r.lapse_rate) for r in lapse_df.itertuples()},
        expense_assumption=ExpenseAssumption(
            fixed_per_policy=float(other["expense_fixed_per_policy"]),
            pct_of_premium=float(other["expense_pct_of_premium"]),
        ),
        discount_rate=float(other["discount_rate"]),
    )
