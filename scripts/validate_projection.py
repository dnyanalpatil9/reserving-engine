"""STEP 3 VALIDATION CHECKPOINT — hand-check pack for one simple policy.

Produces everything needed to verify the projection engine by hand:
  1. Console: all intermediate figures for POL0002 (simplest real policy:
     age 65, 5-year term, SA 600,000, regular annual premium 3,000).
  2. data/validation_POL0002.xlsx: the same figures laid out for checking
     in Excel.
  3. Automated self-test across ALL policies: the net premium reserve must
     satisfy the recurrence  (V(t) + P_net)·(1+i) = qx·SA + (1-qx)·V(t+1)
     at every duration, plus V(0) = 0 and V(n) = 0.

Usage:  python scripts/validate_projection.py
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pandas as pd

from reserving.excel_io import _autosize_and_style, read_assumptions, read_policies
from reserving.projection import ProjectionEngine

CHECK_POLICY_ID = "POL0002"
TOLERANCE = 1e-8  # absolute tolerance (currency units) for identity checks


def recurrence_errors(engine, policy):
    """Max abs error in the reserve recurrence over all durations.

    (V(t) + P_net)·(1+i) = q_{x+t}·SA + (1 - q_{x+t})·V(t+1)

    (While premiums are payable; after the premium term the P_net term is 0.)
    This is an independent identity: if the prospective V(t) values are
    computed correctly, it must hold exactly at every integer duration.
    """
    a = engine.assumptions
    p_net = engine.net_premium(policy)
    worst = 0.0
    for t in range(policy.policy_term):
        q = a.qx(policy.entry_age + t)
        prem = p_net if t < policy.premium_term else 0.0
        lhs = (engine.reserve_at_duration(policy, t) + prem) * (1 + a.discount_rate)
        rhs = q * policy.sum_assured + (1 - q) * engine.reserve_at_duration(policy, t + 1)
        worst = max(worst, abs(lhs - rhs))
    return worst


def main() -> None:
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    book = os.path.join(root, "data", "policy_book.xlsx")
    policies = read_policies(book)
    assumptions = read_assumptions(book)
    engine = ProjectionEngine(assumptions)

    # ------------------------------------------------------------------
    # 1) Automated self-test across the whole book
    # ------------------------------------------------------------------
    worst_recurrence, worst_v0, worst_vn = 0.0, 0.0, 0.0
    for pol in policies:
        worst_recurrence = max(worst_recurrence, recurrence_errors(engine, pol))
        worst_v0 = max(worst_v0, abs(engine.reserve_at_duration(pol, 0)))
        worst_vn = max(worst_vn, abs(engine.reserve_at_duration(pol, pol.policy_term)))
    ok = worst_recurrence < TOLERANCE and worst_v0 < TOLERANCE and worst_vn < TOLERANCE
    print("SELF-TEST over all", len(policies), "policies")
    print(f"  reserve recurrence max error: {worst_recurrence:.2e}  (tolerance {TOLERANCE:.0e})")
    print(f"  V(0) max abs:                 {worst_v0:.2e}")
    print(f"  V(term) max abs:              {worst_vn:.2e}")
    print("  =>", "PASS" if ok else "FAIL")
    if not ok:
        sys.exit(1)

    # ------------------------------------------------------------------
    # 2) Hand-check pack for the chosen simple policy
    # ------------------------------------------------------------------
    pol = next(p for p in policies if p.policy_id == CHECK_POLICY_ID)
    x, n, m = pol.entry_age, pol.policy_term, pol.premium_term
    i = assumptions.discount_rate
    v = 1 / (1 + i)

    print("\n" + "=" * 74)
    print(f"HAND-CHECK PACK — {pol.policy_id}")
    print("=" * 74)
    print(f"  entry age x = {x}, policy term n = {n}, premium term m = {m}")
    print(f"  sum assured = {pol.sum_assured:,.0f}, gross annual premium = {pol.annual_premium:,.0f}")
    print(f"  start date {pol.start_date}, valuation basis {assumptions.assumption_set_id}")
    print(f"  discount rate i = {i:.4%}, v = 1/(1+i) = {v:.8f}")

    # -- PV factors at issue, term by term ------------------------------
    print("\nPV factors at issue (mortality + interest only):")
    print("  j | age x+j |    qx     |  jpx (survival) |   v^j    |  v^(j+1) | "
          "annuity term jpx*v^j | assurance term jpx*qx*v^(j+1)")
    factor_rows = []
    survival = 1.0
    A = 0.0   # term assurance PV factor, accumulates assurance terms
    adue = 0.0  # annuity-due PV factor, accumulates annuity terms
    for j in range(n):
        q = assumptions.qx(x + j)
        ann_term = survival * v**j if j < m else 0.0
        ass_term = survival * q * v ** (j + 1)
        adue += ann_term
        A += ass_term
        print(f"  {j} |   {x+j}    | {q:.6f}  |   {survival:.8f}    | {v**j:.6f} | "
              f"{v**(j+1):.6f} |      {ann_term:.8f}     |        {ass_term:.8f}")
        factor_rows.append({"j": j, "age": x + j, "qx": q, "survival_jpx": survival,
                            "v^j": v**j, "v^(j+1)": v**(j+1),
                            "annuity_term": ann_term, "assurance_term": ass_term})
        survival *= 1 - q

    assert abs(A - engine.term_assurance_pv(x, n)) < 1e-12
    assert abs(adue - engine.annuity_due_pv(x, m)) < 1e-12
    p_net = pol.sum_assured * A / adue
    print(f"\n  A(x,n)  = sum of assurance terms = {A:.8f}")
    print(f"  a-due(x,m) = sum of annuity terms = {adue:.8f}")
    print(f"  NET PREMIUM P = SA * A / a-due = {pol.sum_assured:,.0f} * {A:.8f} / {adue:.8f} "
          f"= {p_net:,.4f}")

    # -- Reserves at each anniversary ------------------------------------
    print("\nReserves per policy in force (prospective):")
    print("  t | A(x+t, n-t) | a-due(x+t, m-t) | PV benefits | PV net prems |     V(t)")
    reserve_rows = []
    for t in range(n + 1):
        A_t = engine.term_assurance_pv(x + t, n - t)
        adue_t = engine.annuity_due_pv(x + t, max(m - t, 0))
        pvb = pol.sum_assured * A_t
        pvp = p_net * adue_t
        V = engine.reserve_at_duration(pol, t)
        print(f"  {t} |  {A_t:.8f} |    {adue_t:.8f} | {pvb:12,.2f} | {pvp:12,.2f} | {V:10,.2f}")
        reserve_rows.append({"t": t, "A(x+t,n-t)": A_t, "adue(x+t,m-t)": adue_t,
                             "PV_benefits": pvb, "PV_net_premiums": pvp, "V(t)": V})

    # -- Reserve at the valuation date ------------------------------------
    val_date = assumptions.effective_date
    exact_dur = (val_date - pol.start_date).days / 365.25
    V_dov = engine.reserve_at_date(pol, val_date)
    print(f"\nReserve at valuation date {val_date}:")
    print(f"  exact duration = {exact_dur:.6f} years -> interpolate V({int(exact_dur)}) and "
          f"V({int(exact_dur)+1})")
    print(f"  V at valuation date = {V_dov:,.2f} per policy in force")

    # -- Full cash-flow projection ----------------------------------------
    proj = engine.project(pol)
    print("\nYear-by-year projection (see reserving/projection.py for conventions):")
    print(proj.drop(columns=["policy_id", "assumption_set_id"]).to_string(index=False))

    # ------------------------------------------------------------------
    # 3) Excel hand-check workbook
    # ------------------------------------------------------------------
    out = os.path.join(root, "data", f"validation_{pol.policy_id}.xlsx")
    inputs = pd.DataFrame(
        [("policy_id", pol.policy_id), ("entry_age x", x), ("policy_term n", n),
         ("premium_term m", m), ("sum_assured", pol.sum_assured),
         ("gross_annual_premium", pol.annual_premium), ("start_date", str(pol.start_date)),
         ("valuation_date", str(val_date)),
         ("assumption_set_id", assumptions.assumption_set_id),
         ("discount_rate i", i), ("v = 1/(1+i)", v),
         ("A(x,n)", A), ("a_due(x,m)", adue), ("net_premium P = SA*A/a_due", p_net),
         ("V at valuation date (interpolated)", V_dov)],
        columns=["quantity", "value"],
    )
    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        inputs.to_excel(writer, sheet_name="Inputs_and_Results", index=False)
        pd.DataFrame(factor_rows).to_excel(writer, sheet_name="PV_Factors_at_Issue", index=False)
        pd.DataFrame(reserve_rows).to_excel(writer, sheet_name="Reserves_by_Duration", index=False)
        proj.to_excel(writer, sheet_name="Projection", index=False)
        for sheet in writer.sheets.values():
            _autosize_and_style(sheet)
    print(f"\nWrote hand-check workbook: {out}")
    print("\n*** CHECKPOINT: verify these figures by hand before Step 4. ***")


if __name__ == "__main__":
    main()
