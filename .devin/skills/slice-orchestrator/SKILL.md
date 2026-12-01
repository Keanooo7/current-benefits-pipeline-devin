---
name: slice-orchestrator
description: Orchestrate multi-slice parallel builds with bounded Author -> Reviewer loops (max 3 rounds) and deterministic journal-based resume using Devin's run_workflow tool. Invoke when executing 4+ independent vertical slices in parallel after Phase 0 contracts are frozen.
---

# Slice Orchestrator

## Goal
Coordinate parallel slice implementers and independent 3-lens reviewers across the frozen hexagonal architecture without file collisions, runaway loops, or lost progress.

## When to Invoke
- ONLY **after** Phase 0 (frozen `domain/`, `ports/`, `pyproject.toml`, `tests/boundary/`) is committed and pushed to `main`.
- When 4+ independent slices are ready to build concurrently. (For 1–3 slices, build directly or use `run_subagent` instead of `run_workflow`.)

## How to Run
Invoke Devin's `run_workflow` tool with:
- `workflow_name`: `"cb-pipeline-slices-v1"`
- `script_path`: `"/home/ubuntu/repos/current-benefits-pipeline/.devin/skills/slice-orchestrator/workflow.py"`
- On interruption/resume, pass the returned `run_id` so completed slices replay instantly.

## Guardrails Built Into `workflow.py`
1. **Disjoint ownership:** Each slice writes ONLY to its own `src/cb_pipeline/<pkg>/` and `tests/unit/test_<pkg>*.py` on branch `slice-XX-<pkg>`.
2. **Bounded Author → Reviewer loop:** Max 3 rounds per slice. Restates full requirements every round to prevent drift; aborts early if reviewer findings repeat verbatim.
3. **Soft time limits:** 20 minutes per implementer, 10 minutes per reviewer (`soft_time_limit_minutes`).
4. **Explicit failure reporting:** `WorkflowAgentError` is caught per slice so one failing slice never hides sibling results; the final summary reports every slice's branch and status.

## Definition of Done
- Every slice either reaches `accepted=true` with a pushed branch or reports an explicit, actionable failure reason.
- Integration & composition-root wiring (`cli/app.py`) runs only after all target slice branches are merged cleanly.
