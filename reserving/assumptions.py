"""
Standard base assumption set for the MVP.

The mortality table here is a PLACEHOLDER approximation, to be replaced with
a real published table (e.g. a CSO/CMI/local statutory table). It follows
Gompertz' law, the classical model that mortality grows exponentially with
age:

    qx = A * exp(B * age),  capped at 1.0

With A = 5e-5 and B = 0.09 this gives a realistic term-life shape, e.g.:
    age 25:  qx ~ 0.00047   (0.47 per mille)
    age 40:  qx ~ 0.00183
    age 55:  qx ~ 0.00704
    age 70:  qx ~ 0.02715
"""

import math
from datetime import date

from reserving.models import AssumptionSet, ExpenseAssumption

# Gompertz parameters for the placeholder mortality table
GOMPERTZ_A = 5e-5
GOMPERTZ_B = 0.09

MIN_TABLE_AGE = 18
MAX_TABLE_AGE = 100


def make_placeholder_mortality_table() -> dict:
    """{age -> qx} for ages 18..100 using the Gompertz approximation above.

    Rates are rounded to 6 decimal places, matching the precision of
    published mortality tables. This also means the rates in the Excel
    workbook are exactly the rates the engine uses (no hidden precision).
    """
    return {
        age: round(min(1.0, GOMPERTZ_A * math.exp(GOMPERTZ_B * age)), 6)
        for age in range(MIN_TABLE_AGE, MAX_TABLE_AGE + 1)
    }


# Typical term-assurance lapse pattern: high in early durations (buyer's
# remorse / affordability), grading down to a flat "ultimate" rate.
# Durations beyond year 6 use the year-6 rate (see AssumptionSet.lapse_rate).
BASE_LAPSE_TABLE = {
    1: 0.10,
    2: 0.08,
    3: 0.06,
    4: 0.05,
    5: 0.04,
    6: 0.03,  # ultimate rate for all later durations
}


def make_base_assumptions(
    assumption_set_id: str = "BASE-2026-v1",
    effective_date: date = date(2026, 1, 1),
) -> AssumptionSet:
    """The base (best-estimate) valuation basis for the MVP."""
    return AssumptionSet(
        assumption_set_id=assumption_set_id,
        effective_date=effective_date,
        description=(
            "MVP base basis: placeholder Gompertz mortality "
            f"(qx = {GOMPERTZ_A}*exp({GOMPERTZ_B}*age)), standard term lapse "
            "pattern, 3.5% flat discount, $60 + 3% of premium expenses."
        ),
        mortality_table=make_placeholder_mortality_table(),
        lapse_table=dict(BASE_LAPSE_TABLE),
        expense_assumption=ExpenseAssumption(
            fixed_per_policy=60.0,   # annual maintenance cost per policy
            pct_of_premium=0.03,     # premium-related expenses while paying
        ),
        discount_rate=0.035,  # flat annual effective valuation rate
    )
