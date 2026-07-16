"""
Board-ready Excel report (Step 6).

Tabs:
    Summary           headline results + method notes (audience: the board)
    Reserves          base reserves aggregated by product / cohort / age band
    Base_vs_Stress    base vs stressed reserves and capital, by cohort
    Policy_Reserves   per-policy base / stressed / capital detail
    Policy_Cashflows  year-by-year projected cash flows, all in-force policies

Formatting conventions:
    - TOTAL rows are live =SUM() formulas over the rows above, so a reader
      can verify the aggregation inside Excel.
    - Money is shown without cents on summary tabs, with cents on
      per-policy tabs (to reconcile against the validation pack).
    - Every tab states the assumption set id(s) used — the audit trail.
"""

from typing import Dict, List, Optional

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

FONT = "Arial"
HEADER_FILL = PatternFill("solid", fgColor="1F4E78")   # dark blue
TOTAL_FILL = PatternFill("solid", fgColor="D9E1F2")    # light blue
TITLE_FONT = Font(name=FONT, bold=True, size=14, color="1F4E78")
HEADER_FONT = Font(name=FONT, bold=True, color="FFFFFF", size=10)
BODY_FONT = Font(name=FONT, size=10)
BOLD_FONT = Font(name=FONT, size=10, bold=True)
THIN_TOP = Border(top=Side(style="thin"))

# number formats by column name; default is General
MONEY0 = "#,##0"
MONEY2 = "#,##0.00"
RATE = "0.000000"
COLUMN_FORMATS: Dict[str, str] = {
    "sum_assured": MONEY0, "annual_premium": MONEY0, "total_reserve": MONEY0,
    "base_reserve": MONEY2, "stressed_reserve": MONEY2, "capital_requirement": MONEY2,
    "net_premium": MONEY2, "premium_income": MONEY2, "expenses": MONEY2,
    "claims": MONEY2, "net_cash_flow": MONEY2,
    "reserve_per_policy_eoy": MONEY2, "reserve_in_force_eoy": MONEY2,
    "qx": RATE, "lapse_rate": RATE,
    "in_force_start": RATE, "in_force_end": RATE, "deaths": RATE, "lapses": RATE,
    "duration_at_valuation": "0.00",
}


def _write_title(ws, row: int, text: str) -> int:
    ws.cell(row=row, column=1, value=text).font = TITLE_FONT
    return row + 2


def _write_note(ws, row: int, text: str, bold: bool = False) -> int:
    ws.cell(row=row, column=1, value=text).font = BOLD_FONT if bold else BODY_FONT
    return row + 1


def _write_table(
    ws,
    df: pd.DataFrame,
    start_row: int,
    title: Optional[str] = None,
    sum_cols: Optional[List[str]] = None,
) -> int:
    """Write a DataFrame as a styled table. If sum_cols is given, append a
    TOTAL row of live =SUM() formulas over those columns. Returns the next
    free row. Total cells can be referenced as f'{col_letter}{total_row}'."""
    row = start_row
    if title:
        ws.cell(row=row, column=1, value=title).font = BOLD_FONT
        row += 1
    header_row = row
    for c_idx, col in enumerate(df.columns, start=1):
        cell = ws.cell(row=row, column=c_idx, value=col)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
    row += 1
    first_data_row = row
    for record in df.itertuples(index=False):
        for c_idx, (col, value) in enumerate(zip(df.columns, record), start=1):
            cell = ws.cell(row=row, column=c_idx, value=value)
            cell.font = BODY_FONT
            if col in COLUMN_FORMATS:
                cell.number_format = COLUMN_FORMATS[col]
        row += 1
    if sum_cols:
        ws.cell(row=row, column=1, value="TOTAL").font = BOLD_FONT
        ws.cell(row=row, column=1).fill = TOTAL_FILL
        for c_idx, col in enumerate(df.columns, start=1):
            cell = ws.cell(row=row, column=c_idx)
            if col in sum_cols:
                letter = get_column_letter(c_idx)
                cell.value = f"=SUM({letter}{first_data_row}:{letter}{row - 1})"
                cell.font = BOLD_FONT
                if col in COLUMN_FORMATS:
                    cell.number_format = COLUMN_FORMATS[col]
            cell.fill = TOTAL_FILL
            cell.border = THIN_TOP
        row += 1
    # widen columns to fit headers/typical content
    for c_idx, col in enumerate(df.columns, start=1):
        width = max(len(str(col)) + 2, 12)
        ws.column_dimensions[get_column_letter(c_idx)].width = min(width, 24)
    return row + 1  # one blank row after the table


def write_board_workbook(
    path: str,
    valuation_date,
    base_basis,
    stress_basis,
    stress_note: str,
    comparison: pd.DataFrame,       # per-policy base/stress from compare_base_vs_stress
    agg_base: Dict[str, pd.DataFrame],   # {"By product": df, ...} base-only summaries (no TOTAL row)
    agg_compare: pd.DataFrame,      # by-cohort base/stress/capital (no TOTAL row)
    cashflows: pd.DataFrame,        # concatenated base-basis projections
) -> None:
    wb = Workbook()
    summary_ws = wb.active
    summary_ws.title = "Summary"

    in_scope = comparison[comparison.in_scope]

    # --- Base_vs_Stress tab (written before Summary so its TOTAL cells can
    # be referenced by formulas on the Summary tab) -------------------------
    ws = wb.create_sheet("Base_vs_Stress")
    r = _write_title(ws, 1, "Base vs Stressed Reserves by Cohort")
    r = _write_note(ws, r, f"Valuation date: {valuation_date}   |   Base basis: "
                           f"{base_basis.assumption_set_id}   |   Stress basis: "
                           f"{stress_basis.assumption_set_id}")
    r = _write_note(ws, r, stress_note)
    r += 1
    table_start = r
    r = _write_table(ws, agg_compare, r,
                     sum_cols=["policy_count", "sum_assured",
                               "base_reserve", "stressed_reserve", "capital_requirement"])
    total_row = r - 2  # row holding the SUM formulas
    cols = list(agg_compare.columns)
    ref = {c: f"Base_vs_Stress!{get_column_letter(cols.index(c) + 1)}{total_row}"
           for c in ("base_reserve", "stressed_reserve", "capital_requirement")}
    ws.freeze_panes = ws.cell(row=table_start + 1, column=1)

    # --- Summary tab -------------------------------------------------------
    ws = summary_ws
    r = _write_title(ws, 1, "Term Assurance Valuation — Board Summary")
    r = _write_note(ws, r, f"Valuation date: {valuation_date}")
    r = _write_note(ws, r, f"Policies in book: {len(comparison)}   |   valued (in force): "
                           f"{len(in_scope)}   |   excluded (lapsed/claimed): "
                           f"{len(comparison) - len(in_scope)}")
    r = _write_note(ws, r, f"Base basis:   {base_basis.assumption_set_id} — {base_basis.description}")
    r = _write_note(ws, r, f"Stress basis: {stress_basis.assumption_set_id}")
    r += 1
    r = _write_note(ws, r, "Results", bold=True)
    for label, key in [("Base reserve", "base_reserve"),
                       ("Stressed reserve", "stressed_reserve"),
                       ("Capital requirement (stressed - base)", "capital_requirement")]:
        ws.cell(row=r, column=1, value=label).font = BODY_FONT
        cell = ws.cell(row=r, column=3, value=f"={ref[key]}")
        cell.font = BOLD_FONT
        cell.number_format = MONEY0
        r += 1
    r += 1
    r = _write_note(ws, r, "Method notes", bold=True)
    for note in [
        "Net premium reserve method: reserve = PV future benefits - PV future net premiums,",
        "computed on mortality and interest only (classical statutory convention; lapses and",
        "expenses are projected in cash flows but excluded from the reserve).",
        "Reserves at the valuation date are interpolated between policy anniversaries.",
        "TOTAL rows throughout this workbook are live =SUM() formulas over the rows shown.",
        stress_note,
    ]:
        r = _write_note(ws, r, note)
    ws.column_dimensions["A"].width = 60
    ws.column_dimensions["C"].width = 18

    # --- Reserves tab (base-basis aggregations) ----------------------------
    ws = wb.create_sheet("Reserves")
    r = _write_title(ws, 1, "Base Reserves — Aggregations")
    r = _write_note(ws, r, f"Valuation date: {valuation_date}   |   Basis: "
                           f"{base_basis.assumption_set_id}")
    r += 1
    for title, df in agg_base.items():
        r = _write_table(ws, df, r, title=title,
                         sum_cols=["policy_count", "sum_assured", "annual_premium",
                                   "total_reserve"])

    # --- Policy_Reserves tab ------------------------------------------------
    ws = wb.create_sheet("Policy_Reserves")
    r = _write_title(ws, 1, "Per-Policy Reserves — Base vs Stress")
    r = _write_note(ws, r, "All policies in the book; out-of-scope (lapsed/claimed) rows "
                           "carry zero reserve.")
    r += 1
    detail_cols = ["policy_id", "status", "entry_age", "sex", "start_date", "policy_term",
                   "premium_term", "sum_assured", "annual_premium", "duration_at_valuation",
                   "base_reserve", "stressed_reserve", "capital_requirement"]
    header_row = r + 0
    r = _write_table(ws, comparison[detail_cols], r,
                     sum_cols=["sum_assured", "base_reserve", "stressed_reserve",
                               "capital_requirement"])
    ws.freeze_panes = ws.cell(row=header_row + 1, column=2)

    # --- Policy_Cashflows tab -----------------------------------------------
    ws = wb.create_sheet("Policy_Cashflows")
    r = _write_title(ws, 1, "Projected Cash Flows by Policy Year (base basis, from issue)")
    r = _write_note(ws, r, "Expected values per policy starting from 1.0 in force at issue. "
                           "Premiums/expenses at start of year, claims at end; see engine "
                           "documentation for conventions.")
    r += 1
    header_row = r
    r = _write_table(ws, cashflows, r)
    ws.freeze_panes = ws.cell(row=header_row + 1, column=3)

    wb.save(path)
