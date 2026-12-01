"""Devin dynamic workflow: bounded Author -> Reviewer loop across vertical slices.

Run via Devin's `run_workflow` tool AFTER Phase 0 contracts (`domain/`, `ports/`,
`tests/boundary/`) are pushed to `main`.
"""

import asyncio
import json

REPO = "current-benefits-pipeline"  # Update to full GitHub repo slug once pushed

SLICES = [
    {
        "id": "slice-01-storage",
        "owned": "src/cb_pipeline/storage/, tests/unit/test_storage.py",
        "spec_refs": "SPEC-01 §5, §9 (Steve-only physical separation), §10 (immutable ledger_rows), §13",
        "goal": "Implement SQLite repositories (StoragePort) with immutable ledger_rows and a physically separate SteveOnlyPort store.",
    },
    {
        "id": "slice-02-dol-ingest",
        "owned": "src/cb_pipeline/ingest/, tests/unit/test_ingest.py",
        "spec_refs": "SPEC-01 §3, §4, §8 (401k Sch C partners) + dol-data-engineer skill invariants",
        "goal": "Implement idempotent DOL 5500, Sch A, 5500-SF, and 401(k) Sch C loaders with 4-col signer coalesce, single-employer/non-CBA filter, and EIN/NAIC medical carrier normalization.",
    },
    {
        "id": "slice-03-scoring",
        "owned": "src/cb_pipeline/scoring/, tests/unit/test_scoring.py",
        "spec_refs": "SPEC-01 §6, §7 (calibrated triggers <=10%, Fit/Timing/Reach, Tiers A/B/C, 8-wk cooldown)",
        "goal": "Implement pure-Python qualification, calibrated trigger detection, Fit/Timing/Reach scoring, Tier derivation, cooldown enforcement, and calibration report helpers.",
    },
    {
        "id": "slice-04-sources",
        "owned": "src/cb_pipeline/sources/, tests/unit/test_sources.py",
        "spec_refs": "SPEC-01 §4, §8, §13 (EDGAR, News/RSS, polite web fetcher, AI-restricted contact enricher)",
        "goal": "Implement pluggable SourcePort & EnricherPort adapters (SEC EDGAR with User-Agent/rate-limit/SPV filter, RSS/News, robots.txt web fetcher with ToS log, contact enricher flagging ai_restricted vendors).",
    },
    {
        "id": "slice-05-verification",
        "owned": "src/cb_pipeline/verification/, tests/unit/test_verification.py",
        "spec_refs": "SPEC-01 §9, §10, §11 (code verifier, LLM wider-than-quote + 10% sample, Green/Amber/Red lanes)",
        "goal": "Implement deterministic claim verifier, LLM wider-than-quote checker with 10% audit sampling, and Green/Amber/Red review-lane router.",
    },
    {
        "id": "slice-06-drafting-delivery",
        "owned": "src/cb_pipeline/drafting/, src/cb_pipeline/delivery/, tests/unit/test_drafting_delivery.py",
        "spec_refs": "SPEC-01 §9, §11, §12, §13, §14 (ledger-only drafts, Monday digest, CSV, hot cards, scoreboard)",
        "goal": "Implement ledger-only drafter (zero access to steve_only or ai_restricted fields), Monday 7:00 PT digest + CSV exporter (with weekly cap), hot cards (<=2/wk), and weekly funnel scoreboard.",
    },
]

AUTHOR_SCHEMA = {
    "type": "object",
    "properties": {
        "branch": {"type": "string"},
        "tests_passed": {"type": "boolean"},
        "summary": {"type": "string"},
    },
    "required": ["branch", "tests_passed", "summary"],
}

REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "accepted": {"type": "boolean"},
        "blocking_findings": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
    },
    "required": ["accepted", "blocking_findings", "summary"],
}

MAX_ROUNDS = 3


async def run_slice(s: dict) -> dict:
    sid = s["id"]
    req_block = json.dumps(s, sort_keys=True)
    feedback = "Implement the slice from scratch on a new branch off `main`."
    prev_findings = None

    for round_idx in range(1, MAX_ROUNDS + 1):
        log(f"[{sid}] round {round_idx}: authoring")
        author_out = await agent(
            prompt=(
                f"Repo: {REPO}\n"
                "Follow `.devin/skills/slice-implementer/SKILL.md` and `.devin/skills/architecture-guard/SKILL.md`.\n"
                f"Slice requirements:\n{req_block}\n"
                f"Round {round_idx} instruction: {feedback}\n"
                f"Push to branch `{sid}` (do not open a PR). Run ruff, mypy, and pytest before reporting."
            ),
            phase="implement",
            label=f"{sid}-r{round_idx}",
            schema=AUTHOR_SCHEMA,
            soft_time_limit_minutes=20,
        )

        log(f"[{sid}] round {round_idx}: reviewing branch {author_out['branch']}")
        review_out = await agent(
            prompt=(
                f"Repo: {REPO}\n"
                "Follow `.devin/skills/pr-reviewer/SKILL.md` strictly in independent context.\n"
                f"Review branch `{author_out['branch']}` against `main` for slice:\n{req_block}\n"
                "Check all 3 lenses (Architecture/Coupling, Domain/Data, Compliance/Safety) and run ruff, mypy, pytest."
            ),
            phase="review",
            label=f"review-{sid}-r{round_idx}",
            schema=REVIEW_SCHEMA,
            soft_time_limit_minutes=10,
        )

        if review_out["accepted"]:
            log(f"[{sid}] ACCEPTED on round {round_idx} ({author_out['branch']})")
            return {"slice": sid, "status": "accepted", "branch": author_out["branch"], "rounds": round_idx}

        findings_key = json.dumps(review_out["blocking_findings"], sort_keys=True)
        if findings_key == prev_findings:
            log(f"[{sid}] STOPPED: repeated review findings on round {round_idx}")
            return {
                "slice": sid,
                "status": "stalled",
                "branch": author_out["branch"],
                "findings": review_out["blocking_findings"],
            }
        prev_findings = findings_key
        feedback = f"Fix these blocking review findings on branch `{author_out['branch']}`:\n{findings_key}"

    log(f"[{sid}] EXHAUSTED max rounds ({MAX_ROUNDS})")
    return {"slice": sid, "status": "max_rounds_exceeded", "branch": sid, "findings": prev_findings}


async def run_slice_safe(s: dict) -> dict:
    try:
        return await run_slice(s)
    except WorkflowAgentError as exc:
        log(f"[{s['id']}] ERROR: {exc}")
        return {"slice": s["id"], "status": "error", "error": str(exc)}


async def main():
    await register_workflow({
        "name": "cb-pipeline-slices-v1",
        "description": "Build and independently review 6 modular vertical slices of the Current Benefits pipeline",
        "soft_time_limit_minutes": 20,
        "phases": [
            {"title": "implement", "detail": "Build vertical slice on isolated branch", "labels": [s["id"] for s in SLICES]},
            {"title": "review", "detail": "Independent 3-lens review (coupling, domain, compliance)", "labels": [f"review-{s['id']}" for s in SLICES]},
        ],
    })
    results = await parallel([(lambda s=s: run_slice_safe(s)) for s in SLICES])
    log("FINAL SUMMARY: " + json.dumps(results, sort_keys=True))


asyncio.run(main())
