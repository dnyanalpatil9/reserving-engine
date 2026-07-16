"""
Service layer: one function that runs the whole valuation pipeline.

Used by the web UI (webapp.py); the CLI scripts remain independent. All
figures come from the same engine modules — this file only orchestrates
and packages results for display.
"""

import os
from dataclasses import dataclass
from typing import Dict

import pandas as pd

from reserving.excel_io import read_assumptions, read_policies
from reserving.report import write_board_workbook
from reserving.runner import ReserveAggregator, ScenarioRunner
from reserving.stress import compare_base_vs_stress, derive_stressed_assumptions


@dataclass
class ValuationRun:
    """Everything the UI needs to display one completed run."""

    valuation_date: str
    base_basis_id: str
    stress_basis_id: str
    mortality_multiplier: float
    lapse_multiplier: float
    book_size: int
    in_force_count: int
    excluded: Dict[str, int]        # status -> count for out-of-scope policies
    base_reserve: float
    stressed_reserve: float
    capital_requirement: float
    by_cohort: pd.DataFrame         # base/stress/capital by start year
    by_age_band: pd.DataFrame       # base reserves by entry-age band
    top_policies: pd.DataFrame      # largest reserves
    report_path: str                # written board workbook


def run_valuation(
    book_path: str,
    mortality_multiplier: float = 1.10,
    lapse_multiplier: float = 0.80,
) -> ValuationRun:
    """Load the input workbook, run base + stressed scenarios, write the
    board report, and return display-ready results."""
    policies = read_policies(book_path)
    base = read_assumptions(book_path)
    stressed = derive_stressed_assumptions(
        base, mortality_multiplier=mortality_multiplier, lapse_multiplier=lapse_multiplier
    )

    base_runner = ScenarioRunner(base)
    base_results = base_runner.run(policies)
    stressed_results = ScenarioRunner(stressed).run(policies)
    comparison = compare_base_vs_stress(base_results, stressed_results)
    in_scope = comparison[comparison.in_scope]

    by_cohort = (
        in_scope.groupby("start_year")
        .agg(policy_count=("policy_id", "count"), sum_assured=("sum_assured", "sum"),
             base_reserve=("base_reserve", "sum"), stressed_reserve=("stressed_reserve", "sum"),
             capital_requirement=("capital_requirement", "sum"))
        .reset_index()
    )

    agg = ReserveAggregator()
    strip_total = lambda df: df[df.iloc[:, 0] != "TOTAL"]
    stress_note = (
        f"Stress: mortality x{mortality_multiplier:g}, lapse x{lapse_multiplier:g}. "
        "The net premium reserve uses mortality and interest only, so the lapse stress "
        "affects projected cash flows but not the reserve."
    )

    report_path = os.path.join(os.path.dirname(os.path.abspath(book_path)), "board_report.xlsx")
    write_board_workbook(
        report_path,
        valuation_date=base.effective_date,
        base_basis=base,
        stress_basis=stressed,
        stress_note=stress_note,
        comparison=comparison,
        agg_base={
            "By product": strip_total(agg.by_product(base_results)),
            "By start-year cohort": strip_total(agg.by_cohort(base_results)),
            "By entry-age band": strip_total(agg.by_age_band(base_results)),
        },
        agg_compare=by_cohort,
        cashflows=base_runner.project_book(policies),
    )

    top = in_scope.nlargest(10, "base_reserve")[
        ["policy_id", "entry_age", "start_date", "policy_term", "sum_assured",
         "base_reserve", "stressed_reserve", "capital_requirement"]
    ]
    excluded = comparison[~comparison.in_scope].status.value_counts().to_dict()

    return ValuationRun(
        valuation_date=str(base.effective_date),
        base_basis_id=base.assumption_set_id,
        stress_basis_id=stressed.assumption_set_id,
        mortality_multiplier=mortality_multiplier,
        lapse_multiplier=lapse_multiplier,
        book_size=len(comparison),
        in_force_count=len(in_scope),
        excluded=excluded,
        base_reserve=float(in_scope.base_reserve.sum()),
        stressed_reserve=float(in_scope.stressed_reserve.sum()),
        capital_requirement=float(in_scope.capital_requirement.sum()),
        by_cohort=by_cohort,
        by_age_band=strip_total(agg.by_age_band(base_results)),
        top_policies=top,
        report_path=report_path,
    )
