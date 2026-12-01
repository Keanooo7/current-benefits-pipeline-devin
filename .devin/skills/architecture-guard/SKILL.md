---
name: architecture-guard
description: Enforce hexagonal (ports-and-adapters) boundaries, loose coupling, and additive slice design across the Current Benefits pipeline codebase. Invoke before designing any new module, changing a shared interface, or reviewing a slice.
---

# Architecture Guard

## Goal
Keep the codebase strictly modular, loosely coupled, and safe to change in small increments by ensuring zero cross-layer leakage and zero breaking edits to frozen contracts without explicit approval.

## When to Invoke
- Before scaffolding Phase 0 contracts (`domain/`, `ports/`)
- Whenever a slice wants to add or modify a shared model or `Protocol`
- During every slice review (Architecture/Coupling lens)

## Non-Negotiable Rules
1. **Dependency direction points inward only:**
   - `domain/` imports ONLY Python stdlib (`dataclasses`, `datetime`, `enum`, `typing`, `re`). Zero I/O, zero third-party SDKs.
   - `ports/` imports ONLY `domain/` and `typing.Protocol`.
   - Business logic (`scoring/`, `verification/`, `drafting/`, `delivery/`) depends ONLY on `domain/` and `ports/` — never on `storage/`, `ingest/`, `sources/`, or `cli/`.
   - Concrete adapters (`storage/`, `ingest/`, `sources/`) implement `ports/` and never import each other.
   - Only `cli/app.py` (the composition root) wires concrete adapters to services.
2. **Physical isolation of `steve_only` and AI-restricted vendor data:**
   - `drafting/` MUST NEVER import `storage.steve_only` or accept `SteveOnlyRecord` / `ai_restricted` fields in its function signatures.
3. **Small, focused modules:**
   - Target <=250 LOC per file; split cohesive pure functions from I/O wrappers.
   - Every function that makes a business decision must be unit-testable with an in-memory fake in <10ms.
4. **Additive changes during parallel slices:**
   - Never edit `domain/` or `ports/` inside a feature slice unless explicitly authorized as a prep commit.

## Definition of Done
- `pytest tests/boundary/test_imports.py` passes with zero violations.
- `mypy src` passes with zero errors.
- New adapters are swappable via constructor injection in `cli/app.py`.
