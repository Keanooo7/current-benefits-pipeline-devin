"""DOL Form 5500, Schedule A, Form 5500-SF, and 401(k) Schedule C ingestion.

Enforces all 9 verified invariants from `.devin/skills/dol-data-engineer/SKILL.md`.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import zipfile
from collections import defaultdict
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from pathlib import Path

from cb_pipeline.domain.models import (
    CarrierContract,
    ClaimType,
    Contact,
    Employer,
    LedgerRow,
    Plan,
    ReferralPartner,
    RenewalDateStatus,
    Signal,
    SourceType,
    SteveOnlyRecord,
    Universe,
)
from cb_pipeline.ports import SteveOnlyPort, StoragePort

SOCAL_ZIPS = frozenset(f"{z:03d}" for z in list(range(900, 929)) + [930, 931])
SLC_ZIPS = frozenset({"840", "841"})

NATIONAL_RECORDKEEPERS = (
    "FIDELITY",
    "ADP ",
    "ADP,",
    "AUTOMATIC DATA PROCESSING",
    "PRINCIPAL",
    "EMPOWER",
    "VANGUARD",
    "CHARLES SCHWAB",
    "SCHWAB",
    "JOHN HANCOCK",
    "TRANSAMERICA",
    "VOYA",
    "ASCENSUS",
    "PAYCHEX",
    "MASSMUTUAL",
    "MASSACHUSETTS MUTUAL",
    "TIAA",
    "T. ROWE PRICE",
    "PRUDENTIAL",
    "LINCOLN FINANCIAL",
    "LINCOLN NATIONAL",
    "MERRILL LYNCH",
    "NATIONWIDE",
    "AMERICAN FUNDS",
    "CAPITAL GROUP",
    "GREAT-WEST",
    "RELIANCE TRUST",
    "MATRIX TRUST",
    "MG TRUST",
    "GUIDELINE",
    "GUSTO",
    "RIPPLING",
    "TRINET",
    "INSPERITY",
    "ALIGHT",
    "MERCER",
    "WILLIS TOWERS",
    "AON ",
    "GALLAGHER",
    "LOCKTON",
    "HUB INTERNATIONAL",
    "USI INSURANCE",
    "ONEAMERICA",
    "MUTUAL OF AMERICA",
    "MORGAN STANLEY",
    "WELLS FARGO",
    "BANK OF AMERICA",
    "JPMORGAN",
    "JP MORGAN",
    "U.S. BANK",
    "US BANK",
    "STATE STREET",
    "NORTHERN TRUST",
    "BNY MELLON",
)


def geo_bucket(state: str | None, zip_code: str | None) -> str | None:
    st = (state or "").strip().upper()
    z3 = re.sub(r"\D", "", zip_code or "")[:3]
    if st == "CA" and z3 in SOCAL_ZIPS:
        return "SoCal"
    if st == "UT" and z3 in SLC_ZIPS:
        return "SLC"
    return None


def coalesce_signer(row: dict[str, str], *, sf: bool = False) -> str:
    cols = (
        (
            "SF_SPONS_SIGNED_NAME",
            "SF_SPONS_MANUAL_SIGNED_NAME",
            "SF_ADMIN_SIGNED_NAME",
            "SF_ADMIN_MANUAL_SIGNED_NAME",
        )
        if sf
        else (
            "SPONS_SIGNED_NAME",
            "SPONS_MANUAL_SIGNED_NAME",
            "ADMIN_SIGNED_NAME",
            "ADMIN_MANUAL_SIGNED_NAME",
        )
    )
    for col in cols:
        val = (row.get(col) or "").strip()
        if val:
            return val
    return ""


def normalize_signer_name(name: str) -> str:
    if not name:
        return ""
    s = name.upper().strip()
    s = re.sub(r"\b(JR|SR|II|III|IV|PHD|MD|CPA|ESQ|SHRM|SPHR|PHR|CEBS|MBA)\b\.?", "", s)
    s = re.sub(r"[^A-Z ]", " ", s)
    toks = [t for t in s.split() if len(t) > 1]
    if len(toks) >= 2:
        return f"{toks[0]} {toks[-1]}"
    return " ".join(toks)


def _to_int(val: str | None) -> int | None:
    try:
        return int(float(val or ""))
    except ValueError:
        return None


def _parse_dol_date(val: str | None) -> date | None:
    s = (val or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    return None


def _next_anniversary(month: int, day: int, as_of: date) -> date:
    year = as_of.year
    for offset in (0, 1, 2):
        y = year + offset
        d = min(day, 28) if month == 2 and day == 29 and (y % 4 != 0) else day
        candidate = date(y, month, d)
        if candidate >= as_of:
            return candidate
    return date(year + 1, month, min(day, 28))


def project_renewal_date(
    policy_to_date: date | None,
    plan_begin_date: date | None,
    as_of: date,
) -> tuple[date | None, RenewalDateStatus]:
    if policy_to_date is not None:
        renewal_start = policy_to_date + timedelta(days=1)
        return _next_anniversary(renewal_start.month, renewal_start.day, as_of), RenewalDateStatus.KNOWN
    if plan_begin_date is not None:
        return _next_anniversary(plan_begin_date.month, plan_begin_date.day, as_of), RenewalDateStatus.ASSUMED
    return None, RenewalDateStatus.UNKNOWN


def _iter_zip_csv(zip_path: Path) -> Iterator[dict[str, str]]:
    with zipfile.ZipFile(zip_path) as zf:
        csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if not csv_names:
            return
        with zf.open(csv_names[0]) as fh:
            reader = csv.DictReader(io.TextIOWrapper(fh, "utf-8", errors="replace"))
            yield from reader


def _stable_id(prefix: str, *parts: str) -> str:
    h = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:12]
    return f"{prefix}-{h}"


def _normalize_carrier_id(ein: str | None, naic: str | None, name: str) -> str:
    clean_ein = re.sub(r"\D", "", ein or "")
    if len(clean_ein) >= 7:
        return f"EIN:{clean_ein}"
    clean_naic = re.sub(r"\D", "", naic or "")
    if clean_naic:
        return f"NAIC:{clean_naic}"
    clean_name = re.sub(r"[^A-Z0-9]", "", name.upper())[:20]
    return f"NAME:{clean_name}"


def _is_national_recordkeeper(name: str) -> bool:
    up = name.upper()
    return any(tok in up for tok in NATIONAL_RECORDKEEPERS)


def _classify_partner(name: str, state: str) -> tuple[str, bool]:
    up = name.upper()
    if any(k in up for k in ("LAW ", "LLP", "ESQ", "ATTORNEY", "COUNSEL", "LEGAL")) and "CPA" not in up and "ACCOUNT" not in up:
        is_ca_attorney = state.upper() == "CA"
        return "attorney", is_ca_attorney
    if any(k in up for k in ("CPA", "ACCOUNT", "AUDIT", "TAX", "LLP")):
        return "cpa", False
    if any(k in up for k in ("TPA", "ADMIN", "PENSION", "RETIREMENT", "ACTUAR", "PLAN SERVICES", "BENEFIT")):
        return "tpa", False
    return "advisor", False


def ingest_universe_a(
    f5500_zip: Path,
    sch_a_zip: Path,
    *,
    form_year: int,
    storage: StoragePort,
    steve_only: SteveOnlyPort,
    as_of: date,
    source_date: date,
    min_participants: int = 100,
    max_participants: int = 999,
) -> int:
    """Ingest Universe A (single-employer non-CBA health plans) for one form year."""
    f5500_url = f"https://www.askebsa.dol.gov/FOIA%20Files/{form_year}/Latest/F_5500_{form_year}_Latest.zip"
    scha_url = f"https://www.askebsa.dol.gov/FOIA%20Files/{form_year}/Latest/F_SCH_A_{form_year}_Latest.zip"
    fetched_at = datetime(source_date.year, source_date.month, source_date.day, 0, 0, 0)

    raw_plans: dict[str, dict[str, str]] = {}
    for row in _iter_zip_csv(f5500_zip):
        geo = geo_bucket(row.get("SPONS_DFE_MAIL_US_STATE"), row.get("SPONS_DFE_MAIL_US_ZIP"))
        if geo is None:
            continue
        if "4A" not in (row.get("TYPE_WELFARE_BNFT_CODE") or "").upper():
            continue
        if (row.get("TYPE_PLAN_ENTITY_CD") or "").strip() != "2":
            continue
        if (row.get("COLLECTIVE_BARGAIN_IND") or "").strip() == "1":
            continue
        part = _to_int(row.get("TOT_ACTIVE_PARTCP_CNT"))
        if part is None:
            part = _to_int(row.get("TOT_PARTCP_BOY_CNT"))
        if part is None or not (min_participants <= part <= max_participants):
            continue
        ack_id = (row.get("ACK_ID") or "").strip()
        if ack_id:
            row["_geo"] = geo
            row["_part"] = str(part)
            raw_plans[ack_id] = row

    # Load Schedule A rows for matched ACK_IDs
    scha_by_ack: dict[str, list[CarrierContract]] = defaultdict(list)
    comm_by_ack: dict[str, tuple[int, int, int]] = defaultdict(lambda: (0, 0, 0))
    for srow in _iter_zip_csv(sch_a_zip):
        ack_id = (srow.get("ACK_ID") or "").strip()
        if ack_id not in raw_plans:
            continue
        prow = raw_plans[ack_id]
        ein = (prow.get("SPONS_DFE_EIN") or "").strip()
        pn = (prow.get("SPONS_DFE_PN") or "").strip()
        cname = (srow.get("INS_CARRIER_NAME") or "").strip()
        cid = _normalize_carrier_id(srow.get("INS_CARRIER_EIN"), srow.get("INS_CARRIER_NAIC_CODE"), cname)
        is_health = (srow.get("WLFR_BNFT_HEALTH_IND") or "").strip() == "1"
        is_sl = (srow.get("WLFR_BNFT_STOP_LOSS_IND") or "").strip() == "1"
        covered = _to_int(srow.get("INS_PRSN_COVERED_EOY_CNT"))
        contract = CarrierContract(
            ein=ein,
            plan_number=pn,
            form_year=form_year,
            carrier_id=cid,
            carrier_name=cname,
            is_health=is_health,
            is_stop_loss=is_sl,
            persons_covered=covered,
            policy_from_date=_parse_dol_date(srow.get("INS_POLICY_FROM_DATE")),
            policy_to_date=_parse_dol_date(srow.get("INS_POLICY_TO_DATE")),
        )
        scha_by_ack[ack_id].append(contract)
        comm = _to_int(srow.get("INS_BROKER_COMM_TOT_AMT")) or 0
        fees = _to_int(srow.get("INS_BROKER_FEES_TOT_AMT")) or 0
        prev_c, prev_f, prev_cov = comm_by_ack[ack_id]
        comm_by_ack[ack_id] = (prev_c + comm, prev_f + fees, max(prev_cov, covered or 0))

    count = 0
    for ack_id, prow in raw_plans.items():
        ein = (prow.get("SPONS_DFE_EIN") or "").strip()
        pn = (prow.get("SPONS_DFE_PN") or "").strip()
        name = (prow.get("SPONSOR_DFE_NAME") or "").strip()
        phone = re.sub(r"\D", "", prow.get("SPONS_DFE_PHONE_NUM") or prow.get("ADMIN_PHONE_NUM") or "")
        part = int(prow["_part"])
        begin_dt = _parse_dol_date(prow.get("FORM_PLAN_YEAR_BEGIN_DATE"))
        plan_year = begin_dt.year if begin_dt else form_year
        signer = coalesce_signer(prow, sf=False)
        signer_norm = normalize_signer_name(signer)
        contracts = tuple(scha_by_ack.get(ack_id, []))
        health_pol_dates = [c.policy_to_date for c in contracts if c.is_health and c.policy_to_date]
        all_pol_dates = [c.policy_to_date for c in contracts if c.policy_to_date]
        pol_to = health_pol_dates[0] if health_pol_dates else (all_pol_dates[0] if all_pol_dates else None)
        renewal_dt, renewal_status = project_renewal_date(pol_to, begin_dt, as_of)
        has_sl = any(c.is_stop_loss for c in contracts)

        employer = Employer(
            ein=ein,
            name=name,
            universe=Universe.A_HEALTH_FILER,
            geo=prow["_geo"],
            city=(prow.get("SPONS_DFE_MAIL_US_CITY") or "").strip(),
            state=(prow.get("SPONS_DFE_MAIL_US_STATE") or "").strip(),
            zip_code=(prow.get("SPONS_DFE_MAIL_US_ZIP") or "").strip()[:5],
            naics=(prow.get("BUSINESS_CODE") or "").strip(),
            phone=phone,
            source_date=source_date,
        )
        storage.upsert_employer(employer)

        plan = Plan(
            ein=ein,
            plan_number=pn,
            form_year=form_year,
            plan_year=plan_year,
            plan_name=(prow.get("PLAN_NAME") or "").strip(),
            participants=part,
            plan_year_begin_date=begin_dt,
            renewal_date=renewal_dt,
            renewal_date_status=renewal_status,
            signer_name=signer,
            signer_norm=signer_norm,
            source_date=source_date,
            is_health=True,
            has_stop_loss=has_sl,
            carriers=contracts,
        )
        storage.upsert_plan(plan)

        # Signer lead contact (never guess an email!)
        if signer:
            storage.upsert_contact(
                Contact(
                    contact_id=_stable_id("ct", ein, signer_norm or signer),
                    ein=ein,
                    name=signer,
                    persona="signer_lead",
                    title="",
                    source=f"form_5500_{form_year}",
                    verified_date=source_date,
                    phone=phone,
                )
            )

        # Immutable ledger row for Form 5500 participant count (keyed with ack_id for amended filings)
        lr_5500 = LedgerRow(
            id=_stable_id("lr5500", ein, pn, str(form_year), ack_id),
            ein=ein,
            source_type=SourceType.FORM_5500,
            url=f5500_url,
            fetched_at=fetched_at,
            max_age_days=730,
            exact_quote=(
                f"PY{form_year} Form 5500 (EIN {ein}, Plan {pn}) for {name} reports "
                f"{part} active participants."
            ),
            claim_type=ClaimType.NUMBER,
            form_year=form_year,
        )
        storage.append_ledger_row(lr_5500)

        # Immutable ledger row for Schedule A carriers + Health Net signal
        if contracts:
            med_names = sorted({c.carrier_name for c in contracts if c.is_health and c.carrier_name})
            carrier_list = ", ".join(med_names[:4]) if med_names else ", ".join(
                sorted({c.carrier_name for c in contracts if c.carrier_name})[:4]
            )
            pol_str = f" with policy ending {pol_to.isoformat()}" if pol_to else ""
            lr_scha = LedgerRow(
                id=_stable_id("lrscha", ein, pn, str(form_year), ack_id),
                ein=ein,
                source_type=SourceType.SCHEDULE_A,
                url=scha_url,
                fetched_at=fetched_at,
                max_age_days=730,
                exact_quote=(
                    f"PY{form_year} Schedule A (EIN {ein}, Plan {pn}) lists carriers: "
                    f"{carrier_list}{pol_str}."
                ),
                claim_type=ClaimType.NEWS,
                form_year=form_year,
            )
            storage.append_ledger_row(lr_scha)

            if any("HEALTH NET" in c.carrier_name.upper() for c in contracts):
                storage.upsert_signal(
                    Signal(
                        signal_id=_stable_id("sig-hn", ein, pn, str(form_year)),
                        ein=ein,
                        signal_type="health_net_exit",
                        summary=f"PY{form_year} Schedule A lists Health Net coverage",
                        observed_at=source_date,
                        ledger_row_id=lr_scha.id,
                        outreach_allowed=True,
                        confirmed=True,
                    )
                )

            # Route broker commissions & fees EXCLUSIVELY to SteveOnlyPort
            comm_amt, fees_amt, max_cov = comm_by_ack[ack_id]
            cpl = round((comm_amt + fees_amt) / max_cov, 2) if max_cov > 0 and (comm_amt + fees_amt) > 0 else None
            exec_note = (
                "High-income professional/biotech NAICS: check executive disability gap."
                if employer.naics[:3] in ("541", "621", "523")
                else ""
            )
            steve_only.upsert_steve_only(
                SteveOnlyRecord(
                    ein=ein,
                    plan_number=pn,
                    form_year=form_year,
                    broker_commission_amt=comm_amt,
                    broker_fees_amt=fees_amt,
                    commission_per_life=cpl,
                    executive_disability_note=exec_note,
                )
            )
        count += 1
    return count


def ingest_universe_b(
    f5500_sf_zip: Path,
    *,
    form_year: int,
    storage: StoragePort,
    source_date: date,
    target_naics_prefixes: tuple[str, ...] | None = None,
    min_participants: int = 10,
    max_participants: int = 99,
) -> int:
    """Ingest Universe B (under-100 retirement-plan filers, excluding Universe A EINs)."""
    sf_url = f"https://www.askebsa.dol.gov/FOIA%20Files/{form_year}/Latest/F_5500_SF_{form_year}_Latest.zip"
    fetched_at = datetime(source_date.year, source_date.month, source_date.day, 0, 0, 0)
    existing_a_eins = {
        e.ein for e in storage.list_employers(include_excluded=True) if e.universe == Universe.A_HEALTH_FILER
    }

    best_by_ein: dict[str, tuple[int, dict[str, str]]] = {}
    for row in _iter_zip_csv(f5500_sf_zip):
        geo = geo_bucket(row.get("SF_SPONS_US_STATE"), row.get("SF_SPONS_US_ZIP"))
        if geo is None:
            continue
        ein = (row.get("SF_SPONS_EIN") or "").strip()
        if not ein or ein in existing_a_eins:
            continue
        naics = (row.get("SF_BUSINESS_CODE") or "").strip()
        if target_naics_prefixes and not any(naics.startswith(p) for p in target_naics_prefixes):
            continue
        part = _to_int(row.get("SF_TOT_ACT_PARTCP_EOY_CNT"))
        if part is None:
            part = _to_int(row.get("SF_TOT_PARTCP_BOY_CNT"))
        if part is None or not (min_participants <= part <= max_participants):
            continue
        prev = best_by_ein.get(ein)
        if prev is None or part > prev[0]:
            row["_geo"] = geo
            best_by_ein[ein] = (part, row)

    count = 0
    for ein, (part, row) in best_by_ein.items():
        name = (row.get("SF_SPONSOR_NAME") or "").strip()
        phone = re.sub(r"\D", "", row.get("SF_SPONS_PHONE_NUM") or "")
        signer = coalesce_signer(row, sf=True)
        signer_norm = normalize_signer_name(signer)
        employer = Employer(
            ein=ein,
            name=name,
            universe=Universe.B_UNDER_100,
            geo=row["_geo"],
            city=(row.get("SF_SPONS_US_CITY") or "").strip(),
            state=(row.get("SF_SPONS_US_STATE") or "").strip(),
            zip_code=(row.get("SF_SPONS_US_ZIP") or "").strip()[:5],
            naics=(row.get("SF_BUSINESS_CODE") or "").strip(),
            phone=phone,
            source_date=source_date,
            size_basis="5500_sf_retirement_participants",
        )
        storage.upsert_employer(employer)
        storage.upsert_plan(
            Plan(
                ein=ein,
                plan_number=(row.get("SF_PLAN_NUM") or "001").strip(),
                form_year=form_year,
                plan_year=form_year,
                plan_name=(row.get("SF_PLAN_NAME") or "").strip(),
                participants=part,
                plan_year_begin_date=_parse_dol_date(row.get("SF_PLAN_YEAR_BEGIN_DATE")),
                renewal_date=None,
                renewal_date_status=RenewalDateStatus.UNKNOWN,
                signer_name=signer,
                signer_norm=signer_norm,
                source_date=source_date,
                is_health=False,
            )
        )
        if signer:
            storage.upsert_contact(
                Contact(
                    contact_id=_stable_id("ct", ein, signer_norm or signer),
                    ein=ein,
                    name=signer,
                    persona="signer_lead",
                    title="",
                    source=f"form_5500_sf_{form_year}",
                    verified_date=source_date,
                    phone=phone,
                )
            )
        storage.append_ledger_row(
            LedgerRow(
                id=_stable_id("lrsf", ein, str(form_year)),
                ein=ein,
                source_type=SourceType.FORM_5500_SF,
                url=sf_url,
                fetched_at=fetched_at,
                max_age_days=730,
                exact_quote=(
                    f"PY{form_year} Form 5500-SF (EIN {ein}) for {name} reports "
                    f"{part} active retirement-plan participants."
                ),
                claim_type=ClaimType.NUMBER,
                form_year=form_year,
            )
        )
        count += 1
    return count


def ingest_401k_partners(
    f5500_zip: Path,
    sch_c_item2_zip: Path,
    *,
    form_year: int,
    storage: StoragePort,
    source_date: date,
    min_employers: int = 5,
) -> int:
    """Extract local referral partners (CPAs, TPAs, advisors, attorneys) from 401(k) Schedule C.

    Excludes national recordkeepers and flags California attorneys (Cal. Ins. Code §1724).
    """
    target_eins = {e.ein for e in storage.list_employers(include_excluded=True)}
    pension_ack_to_ein: dict[str, str] = {}
    for row in _iter_zip_csv(f5500_zip):
        if not (row.get("TYPE_PENSION_BNFT_CODE") or "").strip():
            continue
        ein = (row.get("SPONS_DFE_EIN") or "").strip()
        geo = geo_bucket(row.get("SPONS_DFE_MAIL_US_STATE"), row.get("SPONS_DFE_MAIL_US_ZIP"))
        if target_eins and ein not in target_eins and geo is None:
            continue
        if not target_eins and geo is None:
            continue
        ack_id = (row.get("ACK_ID") or "").strip()
        if ack_id:
            pension_ack_to_ein[ack_id] = ein

    provider_eins_served: dict[str, set[str]] = defaultdict(set)
    provider_meta: dict[str, tuple[str, str, str]] = {}  # key -> (name, prov_ein, state)
    for crow in _iter_zip_csv(sch_c_item2_zip):
        ack_id = (crow.get("ACK_ID") or "").strip()
        emp_ein = pension_ack_to_ein.get(ack_id)
        if not emp_ein:
            continue
        pname = (crow.get("PROVIDER_OTHER_NAME") or "").strip()
        if not pname or _is_national_recordkeeper(pname):
            continue
        pein = re.sub(r"\D", "", crow.get("PROVIDER_OTHER_EIN") or "")
        pstate = (crow.get("PROVIDER_OTHER_US_STATE") or "").strip().upper()
        pkey = pein if len(pein) >= 7 else re.sub(r"[^A-Z0-9]", "", pname.upper())[:24]
        provider_eins_served[pkey].add(emp_ein)
        if pkey not in provider_meta:
            provider_meta[pkey] = (pname, pein, pstate)

    count = 0
    for pkey, served in provider_eins_served.items():
        if len(served) < min_employers:
            continue
        pname, pein, pstate = provider_meta[pkey]
        cat, is_ca_attorney = _classify_partner(pname, pstate)
        storage.upsert_partner(
            ReferralPartner(
                partner_id=_stable_id("rp", pkey),
                name=pname,
                provider_ein=pein,
                category=cat,
                state=pstate,
                employer_count=len(served),
                served_eins=tuple(sorted(served)),
                source=f"schedule_c_401k_{form_year}",
                source_date=source_date,
                is_ca_attorney=is_ca_attorney,
            )
        )
        count += 1
    return count
