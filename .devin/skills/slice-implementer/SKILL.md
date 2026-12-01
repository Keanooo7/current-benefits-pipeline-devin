---
name: slice-implementer
description: Build one self-contained vertical slice of the Current Benefits pipeline using TDD, strict file ownership, and frozen port contracts. Invoke when implementing any numbered slice (slice-01 through slice-07).
---

# Slice Implementer

## Goal
Deliver one complete, cleanly tested vertical slice that satisfies its SPEC-01 v0.4 requirements without touching files outside its assigned ownership boundary.

## Inputs Required Before Coding
- Slice ID and assigned directory (e.g., `src/cb_pipeline/scoring/` + `tests/unit/test_scoring.py`)
- Relevant sections of `docs/SPEC-01-prospect-research.md`
- Frozen contracts in `src/cb_pipeline/domain/` and `src/cb_pipeline/ports/`

## Workflow
1. **Read contracts first:** Inspect `domain/models.py`, `ports/`, and the relevant SPEC-01 sections. Do NOT edit `domain/` or `ports/` unless your prompt explicitly authorizes it.
2. **Write tests first (TDD):**
   - Create unit tests in `tests/unit/test_<slice>.py` covering happy paths, edge cases, and every SPEC-01 invariant for this slice.
   - Use in-memory fake ports (never hit live networks or real Anthropic APIs in unit tests).
3. **Implement minimal, clean code:**
   - Keep pure logic separate from I/O.
   - Use explicit types (`mypy`-clean) and dataclasses.
   - Never swallow exceptions silently; log structured run-log events on errors.
4. **Run all gates locally before reporting done:**
   ```bash
   ruff check src tests
   mypy src
   pytest tests/boundary tests/unit
   ```
5. **Commit cleanly** to your slice branch (`slice-XX-<name>`) with a concise summary of what changed, what was tested, and any open questions.

## Definition of Done
- All files touched are strictly inside the assigned slice surface.
- `ruff check`, `mypy`, `pytest tests/boundary`, and `pytest tests/unit` all pass with zero failures.
- Every SPEC-01 v0.4 requirement assigned to this slice has at least one direct test assertion.
