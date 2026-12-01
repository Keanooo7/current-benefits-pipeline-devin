# SPEC-01 · Pipeline engine (prospect research), v0.4

**Status:** v0.4, 2026-11-30. Replaces v0.3 (same day). Built from: the critic review, three outside reviews, Brendan's four decisions (§1), the day 0–1 data checks (`data/DAY01-CHECKS-2026-11-30.md`), four claim-validation lanes (`validation/LANE-*.md`), and a second agent's independent run (`validation/RECONCILIATION-2026-11-30.md`). Claim IDs in square brackets point to `claims-register.csv`. 🟡 = confirm with Steve. 🆕 = changed in v0.4.
**Price:** $1,800, unchanged ($900 at start, $900 when the §14 test passes). Scope notes in §16.
**One-line purpose:** each Monday, tell Steve **who** to contact, **when**, **why now**, and what to say, with every fact traceable to a source and the drafts ready to skim and send. He makes every contact himself.
**Visual:** Artifact "Current Benefits Pipeline Workflow" (needs the same corrections, see §18).

---

## 1. Decisions from Brendan (2026-11-30)
1. **Employer size is not a hard restriction.** Target 100+ groups and under-100 employers. Two universes, §3.
2. **Licence in emails: California only.** Steve asked for the CA licence only. The Utah side is unverified, see §11.
3. **Minimise Steve's review time.** Automate as much as possible; he reads over a draft before sending. Review lanes, §9.
4. **Success is meetings booked and partners signed, and Steve must turn a profit.** §14.

Also settled: Steve has few LinkedIn connections, so the warm-intro matcher is cut and no connections file is needed. No HubSpot seat yet, so v1 delivers by digest email plus CSV.

## 2. What changed from v0.3, and why
| Change | Evidence |
|---|---|
| 🆕 **Cost benchmark dropped.** Schedule A premium is filled on 2.1% of rows. | D09 refuted |
| 🆕 **Plan year 2025 is a Jan-1 tool.** 88% of Jan-1 plans have a 2025 filing, only 22% of off-cycle plans. Off-cycle accounts stay on PY2024. | D02 |
| 🆕 **Off-cycle is about 46%, not "a third".** | D03 |
| 🆕 **Plan-type filter.** Single employer, not collectively bargained: 3,860 → 3,758 plans. | N09 |
| 🆕 **Signer change is not a trigger.** 22.5% of plans change signer every year. It becomes a contact note. | D08 |
| 🆕 **Triggers recalibrated.** Draft definitions flagged 57% of plans. | D10–D12 |
| 🆕 **Signer name comes from four fields**, including manual signatures. | D07 |
| 🆕 **State records:** California bizfile bans commercial use of its data. | P04, N06 |
| 🆕 **Reply-rate expectations lowered** and Edelman/other statistics softened. | M01, M03 |
| 🆕 **Compliance detail:** licence size and placement, website rule, referral-fee limits, Utah solicitation licence. | R01–R07, N07, N08 |
| 🆕 **Partners come from 401(k) Schedule C**, not health-plan Schedule C or 5500-SF. | D14, D15 |

## 3. Two universes
| | **A. Group-benefit filers** | **B. Under-100 employers** |
|---|---|---|
| Who | SoCal + Salt Lake City employers with a health plan filing, 100–999 participants, **single employer and not collectively bargained: 3,758 plans** (3,860 before the filter) [D01, N09] | SoCal + SLC employers with 10–99 active participants in a retirement-plan filing and no health filing: **about 32,000 to 41,000 depending on method** [D13] |
| Source | DOL Form 5500 + Schedule A. PY2024 is the base; PY2025 is added for Jan-1 plans. | DOL 5500-SF and 5500 pension filings |
| Known | Carriers by line, policy dates, year-on-year change (Jan-1 plans only), signer name, phone | Size, location, industry code, phone, signer name (about 100%). **No carrier, renewal date, partner or role data.** |
| Enters the list by | Renewal window and trigger | A trigger or a referral. Never an assumed renewal date. **Needs a fit filter first** (Steve's industries), because 32k+ cannot be monitored. |
| Messages | Plan-snapshot angle | First-benefits and growing-company angle |
- **Participants are not employees.** Messages say "participants" or "covered" unless the source says employees. In Universe B the figure counts retirement-plan participants, which understates employees.
- **Industry fit is small.** Biotech and physician/medical are 243 of A's plans and 15 of the 264 first-cohort plans [D06]. Do not promise a niche list. 🟡 Steve sets the industries.
- **Self-funded employers who never file are invisible.** Among filers only 2.2% lack Schedule A [D16]. This is a stated limit, not a fixable gap.

## 4. Where the data comes from
| Pipeline | Pull | Access | Refresh |
|---|---|---|---|
| DOL 5500 + Sch A | Participants, plan year, carriers by line, policy dates, signer, phone, stop-loss flag | Public bulk CSV, "Latest" files, keyed on EIN + plan number [P06]. **Coalesce all four signature fields** (admin, sponsor, and their manual variants; SF equivalents). **Compare carriers by carrier EIN or NAIC code, never by name.** | **Monthly** (files refresh about the 1st) |
| DOL 5500-SF + 5500 pension | Universe B | Same | Monthly |
| SEC EDGAR | Form D, 8-K, proxies (exclude pooled funds, SPVs) | Public. Declared User-Agent with contact email, at most 10 requests a second [P03]. | Daily |
| News + press | Company news, carrier notices incl. Health Net | RSS + news-search API | Daily |
| Company sites + job posts | Leadership names, HR and finance openings | Polite fetch, robots.txt respected, ToS check logged | Weekly, Tier A and B only |
| State records 🟡 | Officers | **California:** bizfile terms ban scraping and "exploiting the information for advertising or commercial purposes", so use the official API once its terms are known, or Steve looks names up by hand [P04, N06]. **Utah:** official paid list of officers and registered agents, about $0.05 a record [P05]. | On promotion to Tier A |
| Contact tool 🟡 | CFO and HR contacts | **Trial, none run yet.** Candidates: Fundz ($1,188 a year prepaid, annual billing; monthly price unresolved [V01, N05]), BenefitFlow (no published price [V02]), Apollo (terms bar AI training, resale and scraping [V03]). Scorecard: match rate, bounce rate, phone connect, cost per verified contact, freshness. Sheet: `data/trial_20_accounts.csv` (replace its five Universe B rows with typical 20–60 participant employers). | Per account |
| Steve's data | Staying Current posts, analytics, outcomes | Mia's logins, replies | Weekly |
**Not used:** LinkedIn scraping or automation, **pasting LinkedIn profile content into the system** [P02], any client or employee data, census or claims files, any purchased list until the trial supports it.

## 5. Records
Three record types: **Employer**, **Plan** (EIN, plan number, form year, plan year, participants, carriers by line, policy dates), **Contact** (name, source, verified date). One employer, many plans, many contacts.
- Form year and plan year are stored separately.
- Renewal date status: **known** (Schedule A policy end date), **assumed** (plan year end, labelled, never a talking point) or **unknown** (a valid output). About 90% of plans have a policy date; month and day stay the same year to year for 94.8% [D05].
- Every field carries its source date. A field older than 12 months is flagged.
- Titles do not exist in the 5500 [D07]. A contact's role always needs a second source.

## 6. Qualification
Three visible scores, High / Medium / Low / Unknown, each with a reason: **fit**, **timing**, **reach**. Tiers are derived: **A** a confirmed trigger and timing, or a trigger on a Universe B account · **B** fits and is inside its window, no trigger · **C** watchlist.

**What triggers can and cannot do** 🆕
- Year-on-year triggers (carrier change, headcount) need two filings. Only **22% of off-cycle plans have a second year** [D02], so the first cohort mostly cannot use them. Its triggers come from news, hiring, carrier exits (the Health Net notice), and the Schedule A policy timing.
- **Calibration rule:** no single trigger may flag more than about 10% of plans. Draft definitions flagged 57%, which would flood Tier A [D12].

| Trigger | Status |
|---|---|
| Headcount swing | Provisional **30% and at least 30 heads** (flags about 9% in our run; the second run's 15% figure was 29.8%). Rerun both runs on one universe before locking. [D11] |
| Medical carrier change | Compare by carrier ID, medical contracts only. Measured 20–32% depending on method, too high. **Hand-check 20 plans before it is a trigger.** [D10] |
| New plan signer | **Not a trigger.** 22.5% change every year; 89% are a different surname. Kept as a contact-refresh note. [D08] |
| Funding, new CFO or HR lead, office move | Trigger |
| Carrier market exit (Health Net) | Trigger |
| Fully insured to self-funded (stop-loss appears), crossing 50 or 100 participants, an expected filing missing | Candidate triggers, uncalibrated |

**Starting priors** (not learned): confirmed trigger +3 (two count at most), inside window +3, off-cycle renewal +1, referral path +3, both contacts reachable +2.
**Rules:** no account repeats within 8 weeks without a new signal. Clients and do-not-contact names are excluded. WARN and layoff data may lower an internal score and is never used in outreach 🟡.
**Learning:** fixed priors until about 100 outcomes per segment, then a monthly qualitative review. Steve's edits create proposed rules that Brendan approves. No self-rewriting.
**Peer comparison** 🆕: carrier mix, participant trend, carrier concentration among local peers, and size distribution. **No cost comparison.** Broker commission per covered life exists on 87% of rows and could estimate premium, but it is Steve-only and an estimate.

## 7. Timing
- **Off-cycle renewals are about 46% of plans, Jan 1 about 54%** [D03].
- **First cohort:** renewals Mar 30 to May 31, 2027: **264 plans** (SoCal 237, SLC 27), 100 using PY2025 dates [D06]. Count after the plan-type filter is slightly lower.
- **Window length is still a hypothesis.** Sources conflict: 150–180 days (OneDigital, opinion), RFP out about 4 months before renewal for 100+ lives (Applied Systems), 90 days (Apollo) [M06]. We start warm contact at 150–180 days, direct outreach at about 120, and record each engaged account's renewal-arrival and decision dates so the data settles it. 🟡 Steve's carrier experience first.
- Jan 1 2028 groups ramp from July 2027. Universe B accounts are timed by trigger.

## 8. Contacts and partners
- **Signer name and phone from the 5500** (100% and 99.3%) are leads to the real contact, not the contact. Map two personas: **finance** and **HR**. **Lead with HR where the choice is open**: vendor data puts HR-title replies near 10.9% against under 6% for finance [M03]. Never guess an email.
- **Referral partners are first-class** (decision 4). Source: **Schedule C on the employers' 401(k) filings**. 63% of Universe A employers have one; 1,595 providers, 181 serve five or more employers [D15]. The top names are national recordkeepers (Fidelity, ADP, Principal, Empower), so **exclude those and keep local advisors, CPAs and TPAs**. Health-plan Schedule C is 5.5% populated and 5500-SF carries no provider names, so neither is used [D14].
- **No fees, gifts or finder's payments to any partner** until a licensed adviser has reviewed: California §1724 bars sharing commission or finder's fees with active State Bar members [N07], Utah §31A-23a-504 allows paying an unlicensed referrer only if the pay does not depend on a sale [R07], and Utah limits inducements and gifts [N01].
- **Steve's carrier-years network** comes from one 20-minute "who do you know" call. A connections file is optional.

## 9. Review lanes (decision 3)
| Lane | What | Steve's action |
|---|---|---|
| **Green** | All code checks pass, standard angle, contact verified | Skim and send. Copy-ready, with footer, phone and address assembled. |
| **Amber** | Wording check flagged a risk, or the contact is unverified | Look, then send, edit or skip |
| **Red** | A **deadline, effective date, or statement of what a rule requires**, or anything new | Steve signs off. Not automated away. California's standard is a negligence test, "by the exercise of reasonable care should be known" (§790.03(b)), enforced by the Commissioner [R04]. It does not mention AI, and an error here is still his licence problem. |
**Target:** under about an hour a week, tracked and driven down. **Steve-only data** (broker pay, executive and disability angle) lives in a table the drafting step never receives.

## 10. Verification
- **Ledger row:** `id`, `source_type`, `url`, `fetched_at`, `max_age_days`, `exact_quote`, `claim_type`. Immutable. No row, no sentence.
- **Code checks:** numbers and units appear in the quote · source within age limit (news 90 days, job posts 30, state records 12 months, 5500 latest with its year) · filing year beside every 5500 figure · rounding rule (nearest 10 below 200, nearest 25 above) · banned-topic list · email footer fields.
- **Model check:** "does the claim go wider than the quote?" Verdicts logged, 10% sampled to measure false passes.
- **Deadlines, effective dates and obligations need a primary source**, never a law-firm summary. California statute text must be read on the official site, because every check so far used a mirror.
- Failed sentences are cut and logged.

## 11. Outreach (v1 hypotheses until tested on real conversations)
| Touch | Content |
|---|---|
| Day 0 | LinkedIn connection note, **200 characters or fewer** (300 on Premium), leading with the trigger |
| On accept | Follow-up with the one-pager |
| Day +7 | Email with the snapshot. Goes anyway if the invite was not accepted or there is no LinkedIn profile. |
| Day +14 | Call opener tied to the trigger |
| After 4 touches | Rest 8 weeks. Cycle two lands before the decision point. |
- **Expectations** 🆕: cold email to finance titles about 0.5–1%, LinkedIn about 26% accept and 7% reply. All of that is outreach-vendor data [M03]. Plan on a slow first quarter.
- **LinkedIn:** free accounts get roughly 3–5 personalised notes a month (LinkedIn's own pages disagree) [P01], so **Premium Business is needed**. No automation, scraping or auto-sending.
- **Email footer:** Steve's **CA licence number no smaller than the largest phone, street address or email text, and adjacent to or on the line below his name or title** (§1725.5(c)) [R01]. Business address, opt-out honoured within 10 business days across all contacts at the account, factual subject lines. CAN-SPAM has no business-to-business exception and covers hand-sent one-to-one email [R05]. SPF, DKIM, DMARC on currentbenefits.com.
- **Licence on Utah emails** 🟡: no Utah licence-display rule was found, but that is an absence, and Utah requires a Utah producer licence to solicit Utah employers (§31A-23a-103) [N08]. Steve's signature shows UT Lic. 345783. Putting both numbers on Salt Lake City emails costs nothing. Steve's call.
- **Phone:** manual dialling of business lines only. Scrub vendor mobiles against the national Do Not Call list. No autodialer or SMS [R06].
- **Wording:** the one-pager is general ("how underwriters view groups like yours"). No rate promises, no incumbent criticism.
- **Hot card:** a Tier A trigger mid-week gets a short card, at most two a week.

## 12. Meeting prep, 24 hours before
Filing history, carriers, cost-trend talking points, likely questions, earlier touches, and a **"what the 5500 cannot tell us"** list as discovery questions. Steve-only items sit in a separate block.

## 13. Delivery and run
Sunday night re-score, research the top accounts, draft, verify. **Monday 7:00 PT digest email plus CSV.** HubSpot import when a seat exists. "How we met" required on every deal.
**Stack:** one Python repo in Steve's GitHub on a schedule; ledger in SQLite or Postgres; Claude API in Steve's account. Run log and alerts so a silent failure never produces an empty digest. One-page runbook. Accounts move to Current Benefits ownership at handover. Vendor data that bars AI use (Apollo) never enters the drafting step.

## 14. Success and profit (decision 4)
**Funnel in every digest:** universe → scored → briefed → verified → sent → accepted or replied → meeting → proposal or broker-of-record letter → won.
**Scoreboard:** meetings booked and partners signed, by "How we met" and by trigger.
**Profit test:** cost (build fee, contact tool, API, Steve's hours) against value (the annual commission Steve expects per booked group, then real revenue). Group benefits close on renewal cycles, so the first 90 days may show meetings and partners without closed revenue. Tell Steve now.
**Statistics we may cite** 🆕: Zywave (85% satisfied, 33% evaluate only when something goes wrong) with attribution [M02]; Mercer's 8.2% only as "preliminary, after planned cuts" [M04]. **Do not cite** the Edelman "95% / 89%" figures as written [M01], the Ahrefs 1.74% [M05], or the three Apollo-post statistics (Canadian survey, Sopro cost per lead, J.D. Power).
**Pass test (🟡 thresholds with Steve):** two consecutive weekly digests on time with no hand-holding · a joint 10-brief spot check at 95% or better fact accuracy and correct contacts · Steve rates most briefs 3 or higher · a 90-day meetings and partners goal set before the first digest.

## 15. Build timeline
**Done:** day 0–1 data checks. **Day 1–2:** both universes, signals, tiers (PY2024 base, PY2025 for Jan-1 plans). **Day 3:** contact-tool preview and state-record spike on the 20 accounts. **Day 4:** ledger, verifier, scoring. **Day 5:** drafts, review lanes, digest, CSV. **Day 6–7:** dry run, spot check, runbook, run log. **Cannot be compressed:** Steve's answers, two real weekly digests, vendor trial results, outcome data. Earliest honest acceptance is day 8–15.

## 16. Scope notes
- **Cut:** warm-intro matcher, Health Net list as first deliverable (one trigger among several), cost benchmark, automated Top Hat lookups, a separate events feature, past-employer matching.
- **Under review 🟡:** meeting prep is $1,200 in the proposal's later systems yet sits inside this $1,800. Universe B and the partner track are new work inside the same fee.
- **Outside scope:** Staying Current has no crawlable post pages, and the site shows no address, licence numbers or the word "insurance" on the home page (§1726) [R03, S01, S02]. Flag to Steve; a fix is new work at $95/h.
- **Later, gated:** quoting intake waits for a data agreement. **Legal:** Brendan is not licensed; California and Utah limit what an unlicensed person may do or be paid for [N02]. Get an insurance attorney's read on Brendan's role and pay, and on any partner payment, before anything is sent.

## 17. Questions to settle
1. Industries and ideal employer for each universe. 🟡
2. Steve's typical annual commission per group, by size band. 🟡
3. HubSpot seat: when.
4. The 20-minute carrier-network call.
5. Both licence numbers on Salt Lake City emails, and confirmation his Utah licence covers solicitation. 🟡
6. Whether WARN and layoff data may lower an internal score.
7. Which contact tool, after the trial.
8. Meeting-prep scope.
9. Insurance-attorney review of Brendan's role and any partner payment.
10. Re-read California Insurance Code §1725.5, §1726, §790.03 and §1724 on the official site.
11. Same-universe rerun to set the headcount threshold, and the 20-plan carrier hand check.

## 18. Companion artefacts
`claims-register.csv` and `CLAIM-VALIDATION-WORKFLOW.md` (every sentence above traces to a claim ID). The workflow page still shows v0.3 and needs: the cost benchmark removed, off-cycle at about 45%, signer change moved out of the triggers, trigger thresholds, Universe A at 3,758, the plan-type filter, state-record limits, partner sourcing from 401(k) Schedule C, and the updated outreach expectations.
