---
name: pr-reviewer
description: Independently audit a completed vertical slice across three lenses (Architecture/Coupling, Domain/Data Correctness, Compliance/Safety) and return a structured accept/reject verdict with concrete findings. Invoke in a fresh context (subagent or separate session) after a slice passes automated checks.
---

# PR Reviewer (3-Lens Independent Audit)

## Goal
Catch coupling regressions, SPEC-01 v0.4 data bugs, and compliance/isolation leaks in **independent context** before any slice merges to `main`.

## When to Invoke
- After an Implementer finishes a slice branch and all automated gates (`ruff`, `mypy`, `pytest`) pass.
- MUST run in a fresh context separate from the author (via `run_subagent` or a dedicated `agent()` call in `slice-orchestrator/workflow.py`).

## Three Mandatory Review Lenses
1. **Lens 1 — Architecture & Coupling (`architecture-guard`):**
   - Are all touched files strictly inside the slice's owned directory?
   - Does business logic have zero direct I/O (all external calls behind `ports/` Protocols)?
   - Are functions small, cohesive, and easily swappable? Any duplicated logic or tight coupling?
2. **Lens 2 — Domain & Data Correctness (`dol-data-engineer` + `SPEC-01`):**
   - Do DOL loaders coalesce all 4 signer columns, filter `TYPE_PLAN_ENTITY_CD == '2'` & non-CBA, diff medical carriers by EIN/NAIC, and use PY2024 base + PY2025 overlay?
   - Are trigger thresholds calibrated (<=10% cap), signer-change kept as a contact note (not trigger), and participants never labeled "employees"?
   - Are edge cases tested (nulls, empty CSVs, duplicate EIN+PN, stale dates)?
3. **Lens 3 — Compliance & Safety (`compliance-verifier`):**
   - Can `drafting/` reach `steve_only` or `ai_restricted` vendor fields through any import or parameter?
   - Are failed sentences cut and logged? Do deadlines/rules route to **Red**?
   - Does email output enforce CA §1725.5(c) license size/placement + CAN-SPAM footer?

## Output Contract
Return a concise structured verdict:
- `accepted`: `true` only if **zero** blocking issues exist across all three lenses and all CI checks pass.
- `blocking_findings`: list of concrete `{lens, file_line, issue, required_fix}` items (empty if accepted).
- `non_blocking_notes`: optional small polish suggestions.

## Definition of Done
- Every file in `git diff main...HEAD` was read and audited against all 3 lenses.
- Verdict is strictly evidence-based (file + line + violated rule); no vague feedback.
