"""CLI entrypoint (`cb-pipeline`) for ingest, weekly digest, calibration, and opt-outs."""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

from cb_pipeline.cli.app import PipelineConfig, export_carrier_handcheck, run_ingest, run_weekly
from cb_pipeline.storage import SqliteStorage


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cb-pipeline", description="Current Benefits Prospect Research Pipeline")
    parser.add_argument("--data-dir", type=Path, default=Path("data"), help="Directory for SQLite databases")
    parser.add_argument("--output-dir", type=Path, default=Path("output"), help="Directory for digests & CSVs")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ing = sub.add_parser("ingest", help="Ingest DOL bulk CSV files")
    p_ing.add_argument("--f5500-2024", type=Path)
    p_ing.add_argument("--scha-2024", type=Path)
    p_ing.add_argument("--f5500-2025", type=Path)
    p_ing.add_argument("--scha-2025", type=Path)
    p_ing.add_argument("--sf-2025", type=Path)
    p_ing.add_argument("--schc-2025", type=Path)
    p_ing.add_argument("--naics", nargs="*", default=[])

    p_wk = sub.add_parser("weekly", help="Run weekly scoring, verification, digest & CSV")
    p_wk.add_argument("--as-of", type=str, default=None, help="ISO date YYYY-MM-DD")
    p_wk.add_argument("--max-a", type=int, default=7)
    p_wk.add_argument("--max-b", type=int, default=3)
    p_wk.add_argument("--max-partners", type=int, default=3)

    p_cal = sub.add_parser("carrier-handcheck", help="Export 20 medical carrier changes for manual audit")
    p_cal.add_argument("--out", type=Path, default=Path("output/carrier_handcheck_20.csv"))

    p_opt = sub.add_parser("opt-out", help="Record an account-wide opt-out (CAN-SPAM)")
    p_opt.add_argument("ein", type=str)
    p_opt.add_argument("--reason", type=str, default="STOP reply")

    args = parser.parse_args(argv)
    cfg = PipelineConfig(
        main_db=args.data_dir / "pipeline.db",
        steve_only_db=args.data_dir / "steve_only.db",
        output_dir=args.output_dir,
    )

    if args.cmd == "ingest":
        cfg_ing = PipelineConfig(
            main_db=cfg.main_db,
            steve_only_db=cfg.steve_only_db,
            output_dir=cfg.output_dir,
            target_naics=tuple(args.naics),
        )
        counts = run_ingest(
            cfg_ing,
            f5500_2024=args.f5500_2024,
            scha_2024=args.scha_2024,
            f5500_2025=args.f5500_2025,
            scha_2025=args.scha_2025,
            sf_2025=args.sf_2025,
            schc_2025=args.schc_2025,
        )
        print("Ingest complete:", counts)
        return 0

    if args.cmd == "weekly":
        as_of = date.fromisoformat(args.as_of) if args.as_of else date.today()
        cfg_wk = PipelineConfig(
            main_db=cfg.main_db,
            steve_only_db=cfg.steve_only_db,
            output_dir=cfg.output_dir,
            max_universe_a=args.max_a,
            max_universe_b=args.max_b,
            max_partners=args.max_partners,
        )
        summary = run_weekly(cfg_wk, as_of=as_of)
        print(f"Digest: {summary.digest_path}\nCSV: {summary.csv_path}\nCalibration: {summary.calibration_path}")
        if summary.alerts:
            print("ALERTS:", summary.alerts)
        return 0

    if args.cmd == "carrier-handcheck":
        path = export_carrier_handcheck(cfg, args.out)
        print(f"Exported carrier hand-check to {path}")
        return 0

    if args.cmd == "opt-out":
        store = SqliteStorage(cfg.main_db)
        try:
            n = store.mark_account_opted_out(args.ein)
            print(f"Account-wide opt-out recorded for EIN {args.ein} ({n} contacts suppressed)")
        finally:
            store.close()
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
