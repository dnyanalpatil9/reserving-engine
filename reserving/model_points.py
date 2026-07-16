"""
Importer for external term-assurance model point files.

Source file layout (one row per policy):
    Policy No.      integer identifier
    Policy status   1 = in force, 2 = lapsed, 3 = death claim
    Plan code       10 = without-profit term assurance (SA payable on death
                    during the term)
    AgeLBD          age last birthday at policy commencement (= entry age)
    DOC             date of commencement (= start date)
    Annual Premium  annualised premium
    Bill freq       1/2/4/12 = annual/half-yearly/quarterly/monthly
    SA              sum assured
    DOB             policyholder date of birth
    Policy term     years of cover (5-25, maturity age <= 70)
    PPT             premium paying term (= term if regular premium,
                    term - 5 if limited premium)
    DOM             date of maturity (= DOC + policy term)
    FUP             first unpaid premium date (0 if none / not lapsed)
    DOV             date of valuation

Mapping notes (audit):
    - status codes map to text: 1 -> IN_FORCE, 2 -> LAPSED, 3 -> CLAIMED.
    - SEX IS NOT IN THE SOURCE FILE. It is generated synthetically here,
      deterministically per policy number (~60% M), and marked as such.
      Replace with real data when available; the reserve is unaffected for
      now because the MVP uses a unisex mortality table.
    - Billing frequency is carried through for audit but IGNORED by the
      annual-step projection model: 'Annual Premium' is taken as the
      annualised premium regardless of instalment frequency.
    - DOB / DOM / FUP / DOV are preserved on the Source_Model_Points sheet
      of the output workbook, not on the Policy object (the annual model
      works from entry age, start date and terms).
"""

import random
from datetime import datetime
from typing import List, Tuple

import pandas as pd

from reserving.models import Policy

STATUS_CODE_TO_TEXT = {1: "IN_FORCE", 2: "LAPSED", 3: "CLAIMED"}
TERM_PLAN_CODES = (10,)

SEX_SEED = 20260716  # deterministic synthetic sex assignment (see notes above)
SYNTHETIC_MALE_PROPORTION = 0.60  # typical term-assurance books skew male


def _synthetic_sex(policy_no: int) -> str:
    """Deterministic pseudo-random sex per policy number: stable across
    re-imports and independent of row order or subsetting."""
    return "M" if random.Random(f"{SEX_SEED}-{policy_no}").random() < SYNTHETIC_MALE_PROPORTION else "F"


def read_model_points(path: str) -> Tuple[List[Policy], pd.DataFrame]:
    """Read a model point file; return (policies, source DataFrame).

    The source DataFrame is returned untouched so it can be embedded in the
    output workbook for a verbatim audit trail.
    """
    source = pd.read_excel(path, sheet_name="term assurance data")
    source.columns = [c.strip() for c in source.columns]

    policies = []
    for row in source.itertuples(index=False):
        plan_code = int(row[2])  # 'Plan code'
        if plan_code not in TERM_PLAN_CODES:
            raise ValueError(f"Policy {row[0]}: unsupported plan code {plan_code} (MVP is term only)")
        policy_no = int(row[0])
        policies.append(
            Policy(
                policy_id=f"POL{policy_no:04d}",
                product_type="TERM",
                entry_age=int(row[3]),                 # AgeLBD at commencement
                sex=_synthetic_sex(policy_no),          # SYNTHETIC — not in source
                sum_assured=float(row[7]),              # SA
                annual_premium=float(row[5]),           # Annual Premium (annualised)
                start_date=row[4].date(),               # DOC
                premium_term=int(row[10]),              # PPT
                policy_term=int(row[9]),                # Policy term
                status=STATUS_CODE_TO_TEXT[int(row[1])],
            )
        )
    return policies, source


def validate_model_points(source: pd.DataFrame) -> List[str]:
    """Cross-checks on the source file's internal consistency. Returns a
    list of human-readable problems (empty = clean). These mirror the rules
    stated in the source file's own legend sheet."""
    problems = []
    for row in source.itertuples(index=False):
        pid, status, _, age, doc, _, _, _, dob, term, ppt, dom, fup, _ = row
        # AgeLBD must equal age last birthday at DOC, derived from DOB
        age_at_doc = doc.year - dob.year - ((doc.month, doc.day) < (dob.month, dob.day))
        if age_at_doc != age:
            problems.append(f"Policy {pid}: AgeLBD {age} != age at DOC {age_at_doc}")
        # PPT = term (regular premium) or term - 5 (limited premium)
        if ppt not in (term, term - 5):
            problems.append(f"Policy {pid}: PPT {ppt} is neither term nor term-5 ({term})")
        # DOM = DOC + policy term
        if (dom.year, dom.month, dom.day) != (doc.year + term, doc.month, doc.day):
            problems.append(f"Policy {pid}: DOM {dom.date()} != DOC + term")
        # Maturity age cap from the product rules
        if age + term > 70:
            problems.append(f"Policy {pid}: age at maturity {age + term} exceeds 70")
        # Lapsed policies must have an FUP date. (The FUP column is mixed
        # 0-or-date, so values arrive as plain datetime, not pd.Timestamp.)
        if status == 2 and not isinstance(fup, datetime):
            problems.append(f"Policy {pid}: lapsed but no FUP date")
    return problems
