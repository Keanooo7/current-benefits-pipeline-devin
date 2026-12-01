# Current Benefits Pipeline — Operations Runbook

## 1. Architecture & Data Isolation
- **Operational DB (`data/pipeline.db`):** Employers, Plans, Contacts, Signals, Referral Partners, Outreach Touches, Run Logs, and the **immutable `ledger_rows`** table.
- **Steve-Only DB (`data/steve_only.db`):** Physically separate SQLite file storing Schedule A broker commissions/fees and executive-disability notes. Never imported by `drafting/` or `verification/` (enforced in CI by `tests/boundary/test_imports.py`).

## 2. Running the Pipeline

### Quarterly DOL Bulk Refresh (after EBSA dumps update)
```bash
cb-pipeline --data-dir data --output-dir output ingest \
  --f5500-2024 /path/to/f_5500_2024_latest.csv \
  --scha-2024 /path/to/F_SCH_A_2024_latest.csv \
  --f5500-2025 /path/to/f_5500_2025_latest.csv \
  --scha-2025 /path/to/F_SCH_A_2025_latest.csv \
  --sf-2025 /path/to/f_5500_sf_2025_latest.csv \
  --schc-2025 /path/to/F_SCH_C_PART1_ITEM2_2025_latest.csv
```

### Weekly Monday 7:00 PT Digest & CSV
```bash
cb-pipeline --data-dir data --output-dir output weekly --max-a 7 --max-b 3 --max-partners 3
```
Outputs written to `output/`:
- `monday_digest_YYYY-MM-DD.md` (grouped by Green / Amber / Red review lanes)
- `monday_digest_YYYY-MM-DD.csv` (HubSpot-ready import with `how_we_met=Outbound_Pipeline_5500`)
- `calibration_YYYY-MM-DD.md` (trigger firing rates vs. 10% cap)

### Recording an Account-Wide Opt-Out (CAN-SPAM — 10 Business Days)
```bash
cb-pipeline --data-dir data opt-out <EIN> --reason "STOP reply"
```
This permanently suppresses **all** contacts at that employer EIN from future digests.

## 3. Monitoring, Alerts & Backups
- Every job writes a row to `run_logs` (`status` = `ok`, `alert`, or `error`).
- Automatic alerts fire if:
  1. Any trigger exceeds the **10% firing-rate cap** (`TRIGGER_SPIKE`).
  2. The verifier drops all sentences on **>20%** of drafts (`VERIFIER_DROP_SPIKE`).
  3. Any ingestion or weekly job raises an unhandled exception (`status = error`).
- **Backups:** Copy `data/pipeline.db` and `data/steve_only.db` daily to Current Benefits–owned cloud storage (e.g., encrypted S3/GCS bucket). Keep 30 days of snapshots.

## 4. Pausing / Resuming
- Disable the weekly cron/systemd timer to pause outreach generation without touching stored history or cooldowns.
- Re-enable the timer to resume; 8-week cooldowns and account-wide opt-outs persist in `data/pipeline.db`.

## 5. Adding a New Source Adapter
1. Implement `SourcePort` in `src/cb_pipeline/sources/<new_source>.py`.
2. Return immutable `LedgerRow` + `Signal` pairs (every claim must include `exact_quote`, `url`, `fetched_at`, and `max_age_days`).
3. Wire it in `src/cb_pipeline/cli/app.py`.
4. Run `ruff check src tests && mypy src && pytest`.
