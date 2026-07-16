"""
Stress scenarios: derive a stressed AssumptionSet from a base set.

Because AssumptionSet is immutable, a stress is a NEW assumption set with
its own id, derived from the base by explicit multipliers. The derivation
is recorded in the id and description, so any stressed reserve traces back
to (base set id) + (multipliers).

NOTE ON LAPSE STRESS: the classical net premium reserve is computed on
mortality and interest only (see reserving/projection.py), so a lapse
multiplier changes the projected cash flows but has NO effect on the
reserve. It is still applied and recorded — the cash-flow impact is real,
and a future gross-premium basis would pick it up — but the capital
requirement under this method is driven by the mortality (and any discount)
stress.
"""

from reserving.models import AssumptionSet


def derive_stressed_assumptions(
    base: AssumptionSet,
    mortality_multiplier: float = 1.0,
    lapse_multiplier: float = 1.0,
    stress_id: str = None,
) -> AssumptionSet:
    """New AssumptionSet = base with qx and lapse rates scaled.

    Stressed qx = min(1, base qx * mortality_multiplier), rounded to 6 dp
    (same precision convention as the base table, so the workbook shows
    exactly the rates used). Same for lapse rates.
    """
    if mortality_multiplier <= 0 or lapse_multiplier < 0:
        raise ValueError("Stress multipliers out of range")
    stress_id = stress_id or (
        f"{base.assumption_set_id}-STRESS-mort{mortality_multiplier:g}-lapse{lapse_multiplier:g}"
    )
    return AssumptionSet(
        assumption_set_id=stress_id,
        effective_date=base.effective_date,
        description=(
            f"Stress of {base.assumption_set_id}: mortality x{mortality_multiplier:g}, "
            f"lapse x{lapse_multiplier:g}. {base.description}"
        ),
        mortality_table={
            age: round(min(1.0, qx * mortality_multiplier), 6)
            for age, qx in base.mortality_table.items()
        },
        lapse_table={
            dur: round(min(1.0, rate * lapse_multiplier), 6)
            for dur, rate in base.lapse_table.items()
        },
        expense_assumption=base.expense_assumption,
        discount_rate=base.discount_rate,
    )


def compare_base_vs_stress(base_results, stressed_results):
    """Merge two ScenarioRunner result tables (same book, same valuation
    date) into a per-policy comparison.

    capital_requirement = stressed reserve - base reserve, per policy.
    (Not floored: under a pure mortality-up stress on term assurance it is
    always >= 0; a negative value would indicate a basis error.)
    """
    keep = ["policy_id", "product_type", "status", "in_scope", "entry_age", "sex",
            "start_date", "start_year", "policy_term", "premium_term", "sum_assured",
            "annual_premium", "duration_at_valuation"]
    merged = base_results[keep + ["reserve_per_policy", "assumption_set_id"]].rename(
        columns={"reserve_per_policy": "base_reserve", "assumption_set_id": "base_basis"}
    )
    stressed = stressed_results[["policy_id", "reserve_per_policy", "assumption_set_id"]].rename(
        columns={"reserve_per_policy": "stressed_reserve", "assumption_set_id": "stress_basis"}
    )
    merged = merged.merge(stressed, on="policy_id", validate="one_to_one")
    merged["capital_requirement"] = merged["stressed_reserve"] - merged["base_reserve"]
    return merged
