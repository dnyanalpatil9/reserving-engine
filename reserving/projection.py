"""
ProjectionEngine: year-by-year projection and net premium reserves for a
single term assurance policy on a given (versioned) assumption set.

===========================================================================
METHOD (net premium reserve, classical statutory approach)
===========================================================================

The net premium reserve is computed on MORTALITY AND INTEREST ONLY.
Lapses and expenses appear in the cash-flow projection (they matter for
solvency monitoring) but NOT in the reserve. This is the classical net
premium valuation convention: ignoring lapses is prudent for term business
(lapses release reserves), and expenses are implicitly covered by the
margin between the gross premium and the net premium.

Actuarial quantities (annual model, benefits paid at END of year of death,
premiums paid at START of year — the standard discrete-time conventions):

  Term assurance PV factor for age x, n years  (A¹x:n̄)
      A(x, n) = Σ_{j=0}^{n-1}  jpx · q_{x+j} · v^{j+1}
      where jpx = Π_{i=0}^{j-1} (1 - q_{x+i})  is j-year survival (mortality
      only) and v = 1/(1+i) is the annual discount factor.

  Annuity-due PV factor for age x, m years  (ä x:m̄)
      ä(x, m) = Σ_{j=0}^{m-1}  jpx · v^j

  Net premium (determined AT ISSUE so that the reserve at issue is zero):
      P_net = SA · A(x, n) / ä(x, m)
      x = entry age, n = policy term, m = premium term.

  Net premium reserve at integer duration t (prospective method):
      V(t) = SA · A(x+t, n-t)  -  P_net · ä(x+t, max(m-t, 0))
      V(0) = 0 by construction; V(n) = 0 (term assurance has no maturity
      value). V(t) is per policy in force at duration t.

===========================================================================
CASH-FLOW PROJECTION CONVENTIONS
===========================================================================
  - The projection runs over policy years k = 1..n from issue, tracking the
    expected in-force count starting at 1.0 (probabilities, not lives).
  - Decrement order within a year: deaths first (qx applied to the in-force
    at the start of the year), then lapses at the END of the year among the
    survivors. Lapsed policies pay that year's premium; there is no
    surrender value on term business.
  - Timing: premiums and expenses at the start of the year; claims at the
    end of the year. net_cash_flow is undiscounted.
  - Every output row carries the assumption_set_id (audit trail).
"""

from datetime import date

import pandas as pd

from reserving.models import AssumptionSet, Policy

# Average days per year including leap years; used only to convert a
# calendar date into an exact policy duration for interpolation.
DAYS_PER_YEAR = 365.25


class ProjectionEngine:
    """Projects one policy on one immutable assumption set."""

    def __init__(self, assumptions: AssumptionSet):
        self.assumptions = assumptions

    # ------------------------------------------------------------------
    # Present-value building blocks (mortality + interest only)
    # ------------------------------------------------------------------

    def term_assurance_pv(self, age: int, years: int) -> float:
        """A(x, n): PV of 1 paid at end of year of death within n years.

        A(x, n) = Σ_{j=0}^{n-1}  jpx · q_{x+j} · v^{j+1}
        """
        a = self.assumptions
        pv, survival = 0.0, 1.0  # survival = jpx, starts at 0px = 1
        for j in range(years):
            q = a.qx(age + j)
            pv += survival * q * a.discount_factor(j + 1)
            survival *= 1.0 - q
        return pv

    def annuity_due_pv(self, age: int, years: int) -> float:
        """ä(x, m): PV of 1 paid at the start of each year while alive,
        for at most m years.

        ä(x, m) = Σ_{j=0}^{m-1}  jpx · v^j
        """
        a = self.assumptions
        pv, survival = 0.0, 1.0
        for j in range(years):
            pv += survival * a.discount_factor(j)
            survival *= 1.0 - a.qx(age + j)
        return pv

    # ------------------------------------------------------------------
    # Net premium and reserves
    # ------------------------------------------------------------------

    def net_premium(self, policy: Policy) -> float:
        """P_net = SA · A(x, n) / ä(x, m): the level premium that exactly
        funds the death benefit on the valuation basis, set at issue."""
        return (
            policy.sum_assured
            * self.term_assurance_pv(policy.entry_age, policy.policy_term)
            / self.annuity_due_pv(policy.entry_age, policy.premium_term)
        )

    def reserve_at_duration(self, policy: Policy, t: int) -> float:
        """V(t) = SA · A(x+t, n-t) - P_net · ä(x+t, m-t), per policy in
        force at integer duration t. Zero at issue and at/after maturity."""
        n, m = policy.policy_term, policy.premium_term
        if t <= 0 or t >= n:
            return 0.0
        age_t = policy.entry_age + t
        pv_benefits = policy.sum_assured * self.term_assurance_pv(age_t, n - t)
        pv_net_premiums = self.net_premium(policy) * self.annuity_due_pv(age_t, max(m - t, 0))
        return pv_benefits - pv_net_premiums

    def reserve_at_date(self, policy: Policy, valuation_date: date) -> float:
        """Reserve at an arbitrary calendar date, per policy in force.

        The valuation date generally falls between two policy anniversaries
        (durations t and t+1). MVP approximation: LINEAR INTERPOLATION
        between the anniversary reserves,
            V ≈ (1-f) · V(t) + f · V(t+1),   f = fraction of year elapsed.
        (No separate unearned-premium adjustment — an accepted simplification
        for level annual-premium term business; refine later if needed.)
        """
        exact_duration = (valuation_date - policy.start_date).days / DAYS_PER_YEAR
        if exact_duration < 0:
            raise ValueError(
                f"{policy.policy_id}: valuation date {valuation_date} is before "
                f"policy start {policy.start_date}"
            )
        if exact_duration >= policy.policy_term:
            return 0.0  # cover has expired
        t = int(exact_duration)
        f = exact_duration - t
        return (1.0 - f) * self.reserve_at_duration(policy, t) + f * self.reserve_at_duration(
            policy, t + 1
        )

    # ------------------------------------------------------------------
    # Year-by-year projection
    # ------------------------------------------------------------------

    def project(self, policy: Policy) -> pd.DataFrame:
        """Project the policy from issue to maturity, one row per policy
        year. All counts are expected values starting from 1.0 policy in
        force at issue. See module docstring for conventions."""
        a = self.assumptions
        exp = a.expense_assumption
        net_prem = self.net_premium(policy)

        rows = []
        in_force = 1.0  # expected in-force count at the start of year 1
        for k in range(1, policy.policy_term + 1):
            age_start = policy.entry_age + k - 1
            paying = k <= policy.premium_term  # premiums payable this year?

            # Decrements: deaths from qx on the starting in-force; lapses at
            # year end among survivors (deaths-first convention).
            deaths = in_force * a.qx(age_start)
            lapses = (in_force - deaths) * a.lapse_rate(k)
            in_force_end = in_force - deaths - lapses

            # Cash flows (undiscounted). Premiums/expenses at start of year,
            # claims at end of year.
            premium_income = policy.annual_premium * in_force if paying else 0.0
            expenses = (exp.fixed_per_policy + (exp.pct_of_premium * policy.annual_premium if paying else 0.0)) * in_force
            claims = policy.sum_assured * deaths
            net_cash_flow = premium_income - expenses - claims

            # Reserves at the year-end anniversary (duration t = k).
            reserve_per_policy = self.reserve_at_duration(policy, k)

            rows.append(
                {
                    "policy_id": policy.policy_id,
                    "assumption_set_id": a.assumption_set_id,
                    "policy_year": k,
                    "age_start": age_start,
                    "qx": a.qx(age_start),
                    "lapse_rate": a.lapse_rate(k),
                    "in_force_start": in_force,
                    "deaths": deaths,
                    "lapses": lapses,
                    "in_force_end": in_force_end,
                    "premium_income": premium_income,
                    "expenses": expenses,
                    "claims": claims,
                    "net_cash_flow": net_cash_flow,
                    "net_premium": net_prem if paying else 0.0,
                    "reserve_per_policy_eoy": reserve_per_policy,
                    # Expected reserve for this policy allowing for the
                    # probability it is still in force (incl. lapses):
                    "reserve_in_force_eoy": reserve_per_policy * in_force_end,
                }
            )
            in_force = in_force_end

        return pd.DataFrame(rows)
