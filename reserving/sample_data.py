"""
Synthetic policy book generator for development and validation.

25 term life policies with a fixed random seed, so the book is reproducible:
regenerating always yields the same policies, keeping hand-checked numbers
valid.

The premiums are SYNTHETIC: a simple age-banded rate per mille, not a priced
premium. This is deliberate — under the net premium reserve method the
reserve does not depend on the gross premium, so a rough premium is enough
for realistic-looking cash flow projections.
"""

import random
from datetime import date

from reserving.models import Policy

SAMPLE_SEED = 20260716  # fixed seed => reproducible book
N_POLICIES = 25


def _synthetic_annual_premium(entry_age: int, sum_assured: float, policy_term: int) -> float:
    """Rough term-assurance premium: rate per mille of sum assured, growing
    with entry age and a little with term. Placeholder, not a priced premium.

        rate_per_mille = 1.2 + 0.10 * (entry_age - 25) + 0.02 * policy_term
    """
    rate_per_mille = 1.2 + 0.10 * (entry_age - 25) + 0.02 * policy_term
    return round(sum_assured / 1000.0 * rate_per_mille, 2)


def make_sample_policies(seed: int = SAMPLE_SEED, n: int = N_POLICIES) -> list:
    """Generate the synthetic policy book (list of Policy objects)."""
    rng = random.Random(seed)
    policies = []
    for i in range(1, n + 1):
        entry_age = rng.randint(25, 55)
        policy_term = rng.choice([10, 15, 20, 25])
        # Most term policies are regular premium (premiums payable for the
        # whole term); make ~1 in 5 limited-premium to exercise that case.
        if rng.random() < 0.2 and policy_term > 10:
            premium_term = policy_term - 5
        else:
            premium_term = policy_term
        # Sum assured 50k-500k in 25k steps
        sum_assured = float(rng.randrange(50_000, 500_001, 25_000))
        # Start dates spread over the last 5 years (2021-2025)
        start_date = date(rng.randint(2021, 2025), rng.randint(1, 12), rng.randint(1, 28))
        # Two policies flagged LAPSED so downstream steps must handle status
        status = "LAPSED" if i in (7, 19) else "IN_FORCE"
        policies.append(
            Policy(
                policy_id=f"POL{i:04d}",
                product_type="TERM",
                entry_age=entry_age,
                sex=rng.choice(["M", "F"]),
                sum_assured=sum_assured,
                annual_premium=_synthetic_annual_premium(entry_age, sum_assured, policy_term),
                start_date=start_date,
                premium_term=premium_term,
                policy_term=policy_term,
                status=status,
            )
        )
    return policies
