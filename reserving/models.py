"""
Core data model: Policy and AssumptionSet.

Versioning approach
-------------------
AssumptionSet is a *frozen* (immutable) dataclass. Once constructed it cannot
be modified, so an assumption_set_id always refers to exactly one set of
numbers. Any change — including a stress scenario — must be a NEW
AssumptionSet with a NEW id. Every projection run records the
assumption_set_id it used, giving a complete audit trail from any reserve
figure back to the assumptions that produced it.
"""

from dataclasses import dataclass, field
from datetime import date
from typing import Dict, Mapping, Optional

# ---------------------------------------------------------------------------
# Allowed enumerations (kept as plain constants for easy auditing/extension)
# ---------------------------------------------------------------------------

VALID_SEXES = ("M", "F")
VALID_STATUSES = ("IN_FORCE", "LAPSED", "CLAIMED", "EXPIRED")
VALID_PRODUCT_TYPES = ("TERM",)  # MVP: term assurance only


@dataclass
class Policy:
    """A single term life policy as at the valuation date.

    Fields
    ------
    entry_age      Age exact at policy start (annual model: integer ages).
    sum_assured    Level death benefit payable on death within the term.
    annual_premium Gross office premium actually charged. NOTE: under the
                   net premium reserve method the reserve is independent of
                   the gross premium (a notional net premium is derived from
                   the benefits); the gross premium only drives the premium-
                   income line of the cash flow projection.
    premium_term   Years for which premiums are payable (<= policy_term;
                   equal for regular premium, shorter for limited premium).
    policy_term    Years of death cover from the start date.
    status         Policy status at the valuation date. Only IN_FORCE
                   policies are projected/reserved.
    """

    policy_id: str
    product_type: str
    entry_age: int
    sex: str
    sum_assured: float
    annual_premium: float
    start_date: date
    premium_term: int
    policy_term: int
    status: str = "IN_FORCE"

    def __post_init__(self) -> None:
        # Fail fast on bad data: reserving on silently-wrong inputs is the
        # main failure mode of spreadsheet processes we are replacing.
        if self.product_type not in VALID_PRODUCT_TYPES:
            raise ValueError(
                f"{self.policy_id}: product_type {self.product_type!r} not in "
                f"{VALID_PRODUCT_TYPES}"
            )
        if self.sex not in VALID_SEXES:
            raise ValueError(f"{self.policy_id}: sex must be one of {VALID_SEXES}")
        if self.status not in VALID_STATUSES:
            raise ValueError(f"{self.policy_id}: status must be one of {VALID_STATUSES}")
        if not (18 <= self.entry_age <= 80):
            raise ValueError(f"{self.policy_id}: entry_age {self.entry_age} outside 18-80")
        if self.sum_assured <= 0:
            raise ValueError(f"{self.policy_id}: sum_assured must be positive")
        if self.annual_premium < 0:
            raise ValueError(f"{self.policy_id}: annual_premium cannot be negative")
        if self.policy_term <= 0:
            raise ValueError(f"{self.policy_id}: policy_term must be positive")
        if not (0 < self.premium_term <= self.policy_term):
            raise ValueError(
                f"{self.policy_id}: premium_term must be in 1..policy_term "
                f"({self.premium_term} vs {self.policy_term})"
            )


@dataclass(frozen=True)
class ExpenseAssumption:
    """Annual maintenance expense: fixed amount per in-force policy plus a
    percentage of premium (applied only while premiums are being paid)."""

    fixed_per_policy: float
    pct_of_premium: float  # e.g. 0.03 = 3% of gross premium

    def __post_init__(self) -> None:
        if self.fixed_per_policy < 0 or not (0.0 <= self.pct_of_premium < 1.0):
            raise ValueError("Expense assumptions out of range")


@dataclass(frozen=True)
class AssumptionSet:
    """An immutable, versioned set of valuation assumptions.

    mortality_table  {age -> qx}: probability a life aged x dies within one
                     year. Unisex table for the MVP (sex-distinct tables are a
                     planned refinement; the Policy model already carries sex).
    lapse_table      {duration_year -> lapse rate}: probability an in-force
                     policy lapses during that policy year (duration 1 = first
                     year). Durations beyond the last key use the last key's
                     rate (the "ultimate" lapse rate) — standard table
                     convention, implemented in lapse_rate().
    discount_rate    Flat annual effective valuation interest rate
                     (e.g. 0.035 = 3.5%). Flat curve for the MVP.
    """

    assumption_set_id: str
    effective_date: date
    mortality_table: Mapping[int, float]
    lapse_table: Mapping[int, float]
    expense_assumption: ExpenseAssumption
    discount_rate: float
    description: str = ""

    def __post_init__(self) -> None:
        if not self.assumption_set_id:
            raise ValueError("assumption_set_id is required (versioning)")
        for age, qx in self.mortality_table.items():
            if not (0.0 <= qx <= 1.0):
                raise ValueError(f"{self.assumption_set_id}: qx at age {age} = {qx} outside [0, 1]")
        for dur, rate in self.lapse_table.items():
            if not (0.0 <= rate <= 1.0):
                raise ValueError(
                    f"{self.assumption_set_id}: lapse rate at duration {dur} = {rate} outside [0, 1]"
                )
        if not (-0.05 <= self.discount_rate <= 0.25):
            raise ValueError(f"{self.assumption_set_id}: discount_rate {self.discount_rate} implausible")

    # -- Lookup helpers (all assumption access goes through these) ----------

    def qx(self, age: int) -> float:
        """Mortality rate for a life aged `age`. Missing ages are an error,
        not a silent default: the table must cover every projected age."""
        try:
            return self.mortality_table[age]
        except KeyError:
            raise KeyError(
                f"{self.assumption_set_id}: mortality table has no rate for age {age} "
                f"(table covers {min(self.mortality_table)}-{max(self.mortality_table)})"
            ) from None

    def lapse_rate(self, duration_year: int) -> float:
        """Lapse rate for the given policy year (1-based). Durations past the
        end of the table use the final ("ultimate") rate."""
        if duration_year < 1:
            raise ValueError(f"duration_year must be >= 1, got {duration_year}")
        max_dur = max(self.lapse_table)
        return self.lapse_table[min(duration_year, max_dur)]

    def discount_factor(self, years: float) -> float:
        """Present value of 1 payable in `years` years: v^t = (1 + i)^(-t)."""
        return (1.0 + self.discount_rate) ** (-years)
