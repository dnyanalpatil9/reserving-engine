"""
ScenarioRunner: run the ProjectionEngine across a policy book on one
(versioned) assumption set. ReserveAggregator: summarise the results by
product and cohort.

Scope rules (audit):
  - Only IN_FORCE policies are valued. LAPSED and CLAIMED policies carry no
    reserve (term assurance has no surrender value; death claims are paid,
    not reserved, once settled). Excluded policies are reported, not
    silently dropped.
  - An IN_FORCE policy whose term has already expired at the valuation date
    gets a zero reserve and is flagged in the results (expired_cover=True) —
    that is a data-quality signal for the insurer to update statuses.
  - Every output row carries assumption_set_id and valuation_date.
"""

from datetime import date
from typing import List

import pandas as pd

from reserving.models import AssumptionSet, Policy
from reserving.projection import DAYS_PER_YEAR, ProjectionEngine


class ScenarioRunner:
    """Runs one assumption set over a book of policies."""

    def __init__(self, assumptions: AssumptionSet):
        self.assumptions = assumptions
        self.engine = ProjectionEngine(assumptions)

    def run(self, policies: List[Policy], valuation_date: date = None) -> pd.DataFrame:
        """Value every IN_FORCE policy at the valuation date.

        Returns one row per policy in the book (all statuses), with
        reserve_per_policy = 0 for policies out of scope, so the output
        always reconciles 1:1 against the input book.

        valuation_date defaults to the assumption set's effective date.
        """
        val_date = valuation_date or self.assumptions.effective_date
        rows = []
        for pol in policies:
            in_scope = pol.status == "IN_FORCE"
            duration = (val_date - pol.start_date).days / DAYS_PER_YEAR
            expired = duration >= pol.policy_term
            reserve = self.engine.reserve_at_date(pol, val_date) if in_scope else 0.0
            rows.append(
                {
                    "policy_id": pol.policy_id,
                    "product_type": pol.product_type,
                    "status": pol.status,
                    "in_scope": in_scope,
                    "entry_age": pol.entry_age,
                    "sex": pol.sex,
                    "start_date": pol.start_date,
                    "start_year": pol.start_date.year,  # cohort key
                    "policy_term": pol.policy_term,
                    "premium_term": pol.premium_term,
                    "sum_assured": pol.sum_assured,
                    "annual_premium": pol.annual_premium,
                    "duration_at_valuation": duration,
                    "expired_cover": in_scope and expired,
                    "net_premium": self.engine.net_premium(pol) if in_scope else 0.0,
                    "reserve_per_policy": reserve,
                    "assumption_set_id": self.assumptions.assumption_set_id,
                    "valuation_date": val_date,
                }
            )
        return pd.DataFrame(rows)

    def project_book(self, policies: List[Policy]) -> pd.DataFrame:
        """Full year-by-year projections for every IN_FORCE policy,
        concatenated (one row per policy per policy year). Used for the
        policy-level cash flow tabs of the export."""
        frames = [self.engine.project(p) for p in policies if p.status == "IN_FORCE"]
        return pd.concat(frames, ignore_index=True)


# Entry-age bands for cohort reporting (right-open: 30-39 means 30 <= age < 40)
AGE_BAND_EDGES = [0, 30, 40, 50, 60, 200]
AGE_BAND_LABELS = ["<30", "30-39", "40-49", "50-59", "60+"]


class ReserveAggregator:
    """Summarises a ScenarioRunner result table.

    Aggregation is a plain group-by + sum of the per-policy results, so any
    summary cell can be reconciled by filtering the policy-level table —
    no re-calculation happens here.
    """

    SUM_COLS = ["sum_assured", "annual_premium", "reserve_per_policy"]

    def _summarise(self, results: pd.DataFrame, by: List[str]) -> pd.DataFrame:
        in_scope = results[results.in_scope].copy()
        if "age_band" in by:
            in_scope["age_band"] = pd.cut(
                in_scope.entry_age, bins=AGE_BAND_EDGES, labels=AGE_BAND_LABELS, right=False
            )
        summary = (
            in_scope.groupby(by, observed=True)
            .agg(
                policy_count=("policy_id", "count"),
                sum_assured=("sum_assured", "sum"),
                annual_premium=("annual_premium", "sum"),
                total_reserve=("reserve_per_policy", "sum"),
            )
            .reset_index()
        )
        # Grand-total row for reconciliation against the policy-level table
        total = summary[["policy_count", "sum_assured", "annual_premium", "total_reserve"]].sum()
        summary.loc[len(summary)] = {**{c: "TOTAL" for c in by}, **total.to_dict()}
        summary["policy_count"] = summary["policy_count"].astype(int)
        return summary

    def by_product(self, results: pd.DataFrame) -> pd.DataFrame:
        return self._summarise(results, ["product_type"])

    def by_cohort(self, results: pd.DataFrame) -> pd.DataFrame:
        """Cohort = calendar year the policy started."""
        return self._summarise(results, ["start_year"])

    def by_age_band(self, results: pd.DataFrame) -> pd.DataFrame:
        return self._summarise(results, ["age_band"])
