"""
reserving — a lightweight, auditable actuarial reserving engine for term life.

MVP scope:
    - Term assurance only (level sum assured, regular or limited premium).
    - Net premium reserve method (PV future benefits - PV future net premiums).
    - Annual time steps.

Design principles:
    - Every actuarial formula is written out and commented where it is used.
    - Assumption sets are immutable and versioned: every result must be
      traceable to a specific assumption_set_id.
"""

from reserving.models import Policy, AssumptionSet, ExpenseAssumption

__all__ = ["Policy", "AssumptionSet", "ExpenseAssumption"]

__version__ = "0.1.0"
