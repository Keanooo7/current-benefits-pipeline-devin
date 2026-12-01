# Architecture & Agentic Engineering Workflow — Current Benefits Pipeline

Canonical product spec: `docs/SPEC-01-prospect-research.md` (v0.4).

## 1. Design Principles (Modular, Loosely Coupled, Agile)

1. **Hexagonal (Ports & Adapters) Architecture:** Pure domain logic lives in `domain/`, `scoring/`, and `verification/` with **zero I/O** (no `sqlite3`, no HTTP, no LLM SDKs). Every external dependency sits behind a `typing.Protocol` in `ports/` so any adapter (SQLite → Postgres, Apollo → Hunter, CSV → HubSpot, FakeLLM → Claude) swaps without touching business logic.
2. **Contract-First Prep Before Parallelism:** Shared contracts (`domain/models.py`, `ports/*.py`, DB schema, `pyproject.toml`) are frozen in **Phase 0** before any feature slice runs. After Phase 0, every slice owns a strictly disjoint directory so agents never collide on shared files.
3. **Mechanical Boundary Enforcement:** `tests/boundary/test_imports.py` uses Python's `ast` module in CI to fail builds if:
   - `domain/` imports any I/O library (`sqlite3`, `urllib`, `httpx`, `requests`, `anthropic`)
   - `drafting/` imports `storage.steve_only` or any AI-restricted contact field
   - Any feature package imports another adapter's internals instead of `ports/`
4. **Physical Isolation of Sensitive Data:** `steve_only` data (broker commissions, fees, executive/disability angle) lives in a **separate SQLite table/repository (`storage/steve_only.py`)** that the drafting service cannot receive via dependency injection or import. Vendor fields flagged `ai_restricted=True` (e.g., Apollo) are stripped before any LLM call.
5. **Small-Increment Shipping:** Every feature ships as one vertical slice (100–400 LOC + unit tests + boundary check) on its own branch, passing automated checks + independent review before merge.

---

## 2. Module Map & Ownership Boundaries

```text
src/cb_pipeline/
├── domain/        # Frozen in Phase 0: Employer, Plan, Contact, LedgerRow, Brief, Draft, Score, Enums (ZERO I/O)
├── ports/         # Frozen in Phase 0: StoragePort, SteveOnlyPort, SourcePort, EnricherPort, LLMPort, MailerPort
├── storage/       # Slice 1: SQLite repos, immutable ledger_rows, physically separate steve_only repo
├── ingest/        # Slice 2: DOL 5500, Sch A, 5500-SF, 401(k) Sch C loaders
├── scoring/       # Slice 3: Calibrated triggers (<=10% cap), Fit/Timing/Reach, Tiers A/B/C, 8-wk cooldown
├── sources/       # Slice 4: Pluggable adapters (SEC EDGAR, News/RSS, polite web fetcher, contact enricher)
├── verification/  # Slice 5: Deterministic code verifier + LLM wider-than-quote (10% sample) + Green/Amber/Red router
├── drafting/      # Slice 6: Ledger-only drafter (no steve_only, no ai_restricted fields)
├── delivery/      # Slice 6: Monday 7:00 PT digest, CSV export, hot cards (<=2/wk), funnel scoreboard
└── cli/           # Slice 7: Composition root (app.py), scheduled CLI, idempotent run log, failure/spike alerts
```

---

## 3. Devin Skills vs. Agents vs. Orchestration

| Primitive | What it is in Devin | Role in this project |
|---|---|---|
| **Skill** (`.devin/skills/<name>/SKILL.md`) | Reusable procedural contract loaded into any session. Has **one measurable Goal**, trigger, owned surface, invariants, and Definition of Done. | Encodes domain rules, compliance laws, and coding standards once so every agent follows them automatically. |
| **Agent** (Devin session / subagent) | A bounded execution context with a single task and narrow file ownership. | **Implementer** builds 1 slice; **Reviewer** audits in *independent context* using 3 lenses (coupling, domain, compliance). |
| **Orchestrator** (`.devin/skills/slice-orchestrator/workflow.py`) | Deterministic Python script run via Devin `run_workflow`. | Runs bounded **Author → Reviewer** loops (max 3 rounds, abort on repeated findings) across independent slices with journal-based resume and ACU tracking. |

### Skill Inventory (6 Repo Skills)
1. **`architecture-guard`** — *Goal:* Keep the codebase hexagonal, loosely coupled, and free of boundary violations across every slice.
2. **`slice-implementer`** — *Goal:* Deliver one complete, tested, additive vertical slice strictly within its assigned directory and port contracts.
3. **`dol-data-engineer`** — *Goal:* Guarantee all DOL Form 5500 / Schedule A / 5500-SF / 401(k) Schedule C ingestion obeys the verified Day 0–1 data invariants.
4. **`compliance-verifier`** — *Goal:* Guarantee zero unverified claims, zero Steve-only or AI-restricted data leaks into drafts, and strict CA/UT insurance-code compliance.
5. **`pr-reviewer`** — *Goal:* Independently audit a slice across three lenses (Architecture/Coupling, Domain/Data, Compliance/Safety) and return a structured pass/fail verdict.
6. **`slice-orchestrator`** — *Goal:* Orchestrate multi-slice parallel builds with bounded Author → Reviewer loops and deterministic resume via Devin `run_workflow`.

---

## 4. Agile Execution & Review Cadence

```text
Phase 0 (Prep — 1 session, main branch)
  └─ Freeze domain/, ports/, pyproject.toml, tests/boundary/, CI checks
       │
Phase 1 (Vertical Slices — parallel or sequential, each on slice-XX branch)
  ├─ Slice 1: storage/           ──► [CI + Independent 3-Lens Review (max 3 rounds)] ──► Merge
  ├─ Slice 2: ingest/            ──► [CI + Independent 3-Lens Review (max 3 rounds)] ──► Merge
  ├─ Slice 3: scoring/           ──► [CI + Independent 3-Lens Review (max 3 rounds)] ──► Merge
  ├─ Slice 4: sources/           ──► [CI + Independent 3-Lens Review (max 3 rounds)] ──► Merge
  ├─ Slice 5: verification/      ──► [CI + Independent 3-Lens Review (max 3 rounds)] ──► Merge
  ├─ Slice 6: drafting+delivery/ ──► [CI + Independent 3-Lens Review (max 3 rounds)] ──► Merge
  └─ Slice 7: cli/ + RUNBOOK.md  ──► [CI + Independent 3-Lens Review (max 3 rounds)] ──► Merge
       │
Phase 2 (End-to-End Dry Run on live DOL PY2024+PY2025 data)
  └─ Generate real Monday digest + CSV + 10-brief spot-check audit + calibration report
```

### Mandatory Automated Gates (every slice, before review)
1. `ruff check src tests` (zero lint errors)
2. `mypy src` (strict typing on domain & ports, zero errors)
3. `pytest tests/boundary` (import-boundary enforcement passes)
4. `pytest tests/unit` (100% pass, fast <5s, zero network/disk I/O)
5. `pytest tests/integration` (when touching storage, ingest, or CLI)
