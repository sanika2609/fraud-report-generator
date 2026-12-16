# Phase 2: Design

> **Final version (Step 10, 2026-12-01).** This file describes the app **as it was really built**. It was checked against the code, the real database (`data/fraud_poc.db`) and the 213 passing tests. **Updated 2026-12-16** for Steps 8A–8C and the Phase 4 fixes (backup model, interrupted reports): 352 passing tests. Everything that differs from the original Step 1–2 design is listed in section 2.11, "Changes since the original design", with the reason for each change.

## 1. What this phase is
Design is where we decide **how** the app is built: how data moves through it, where each file lives, how the database is laid out, and which rules keep it safe. It works like a building plan. This final version is the "as-built" plan: it shows what was actually built, so the next person can trust it.

## 2. What we did in this project

### 2.1 The flow (one case, start to finish)
```
 Analyst logs in (role: analyst)
        │
        ▼
 1. Alert list (search + filters) → case page (read-only evidence) → "Generate report"
    for one OPEN alert (e.g. A-1001); a second run for the same alert is refused (409)
        │
        ▼
 2. COLLECT (SQL only)      collector.collect_case(): every query filtered by alert_id AND customer_id;
                            gaps marked "data not available"; each flagged debit linked to its login
        │
        ▼
 3. TIMELINE                timeline.build_timeline(): all transactions + log events, sorted by (time, ID)
        │
        ▼
 4. GUIDANCE (ChromaDB)     vector_store.guidance_for_case(): up to 6 guideline / past-report chunks
                            for WORDING only (optional - if missing, the report still runs)
        │
        ▼
 5. LOOP A (max 3 attempts) prompt → model → JSON claims → 11 tally checks (plain Python)
        │   ├─ all pass ─────────────► report status "draft"
        │   ├─ errors, tries left ───► fix prompt with the exact errors → next attempt
        │   ├─ errors after 3 tries ─► report status "needs_manual_attention" (errors kept)
        │   └─ model unreachable ────► report status "error" (after retries + backup model)
        │   (every attempt → loop_runs table + runs/<alert>/<time>/attempt_N/)
        ▼
 6. REVIEW SCREEN           draft (with clickable source IDs) | evidence of THIS alert only
        │   failed checks / rejection reason shown in plain words
        │   edit a section (category + reason → analyst_feedback = LOOP B)
        │   re-run checks on my edits (text check)
        │   reject (reason required → analyst_feedback)
        ▼
 7. APPROVE                 only a logged-in ANALYST; must choose own risk rating + action;
        │                   a failed report also needs "I have checked the errors manually"
        ▼
 8. FILE                    only possible after approval (app check + SQLite trigger)
        
 Any time: EXPORT (PDF/Word, full or 2-page note) - "DRAFT - NOT APPROVED" on every page until approved.
 Compliance head / admin: METRICS page.   Admin: AUDIT LOG page.   Every action above → audit_log.
```

### 2.2 Final folder structure (one line per file)
```
fraud-report-generator/
├── CLAUDE.md                     project context and rules for the AI assistant
├── README.md                     what each folder is for + the main commands
├── requirements.txt              pinned Python libraries (pytest, python-dotenv, requests, Flask,
│                                 reportlab, python-docx, pypdf, chromadb, posthog)
├── pytest.ini                    test settings (code in app/ and checks/, tests in tests/)
├── .env.example                  template for the private .env (API key, model, secret key, embeddings)
├── .gitignore                    never save .env, .venv/, the database, data/backups/, runs/, data/chroma/
│
├── app/                          main code
│   ├── db_setup.py               creates the 10 SQLite tables + the "filed" triggers; get_connection()
│   ├── load_dummy_data.py        wipes and fills the database from data/cases/ + 3 demo users
│   ├── view_case.py              prints one case from the database (Step 3 helper)
│   ├── collector.py              collect_case(): all evidence for one alert, SQL only, gaps marked
│   ├── timeline.py               build_timeline(): one time-ordered list of events
│   ├── run_collector.py          prints the collected evidence and timeline for one alert
│   ├── model_client.py           the ONLY file that calls a model (Gemini + optional backup model;
│   │                             retries 429/503 and short internet drops; Ollama placeholder)
│   ├── prompt_builder.py         fills the prompt files with template, guidance, case data, timeline
│   ├── generator.py              one model call + JSON parsing + saving the run (used by the loop)
│   ├── run_generator.py          prints one unchecked draft (Step 5 helper)
│   ├── loop.py                   run_report_loop(): Loop A - draft → 11 checks → fix, max 3 attempts
│   ├── run_loop.py               runs Loop A for one alert and prints each attempt (--tamper, --offline)
│   ├── fake_model.py             a rule-based stand-in for the model (tests and offline demos; NOT AI)
│   ├── vector_store.py           ALL ChromaDB code: ingest, search, guidance for a case, embeddings
│   ├── ingest_knowledge.py       builds the ChromaDB store from data/knowledge/
│   ├── search_guidance_demo.py   asks the ChromaDB store a question and prints the matches
│   ├── renderer.py               claims → readable section text with [IDs] → HTML via the layout file
│   ├── short_note.py             builds the 2-page note by picking lines from the full report
│   ├── exporter.py               PDF (reportlab) and Word (python-docx) export with the DRAFT mark
│   ├── metrics.py                calculates the metrics, or "no data yet"
│   ├── users.py                  demo users, password hashing, login check, role names
│   ├── audit.py                  write_audit(): one who/what/when row
│   ├── show_feedback.py          lists analyst feedback grouped by section and category (report only)
│   ├── web.py                    the Flask web app (routes, roles, actions, export, metrics)
│   ├── templates/
│   │   ├── base.html             page frame: top bar, menu by role, messages
│   │   ├── login.html            login form
│   │   ├── alerts.html           alert list: search, filters, reports with reason lines
│   │   ├── case.html             read-only case page for one alert (Step 8A)
│   │   ├── _generate.html        the Generate button and "draft already exists" question
│   │   ├── audit.html            audit log page (admin only, Step 8A)
│   │   ├── review.html           review screen: draft | evidence, plain-words warnings, REJECTED box,
│   │   │                         actions, export links
│   │   ├── metrics.html          metrics page (numbers, explanations, CSS bars)
│   │   └── error.html            friendly error page (400/403/404/409)
│   └── static/
│       ├── style.css             all styling
│       ├── review.js             clickable source IDs; fills the section editor
│       └── generate.js           disables Generate at once and shows "Generating..."
│
├── checks/                       the safety net, kept apart from app code
│   ├── report_checks.py          the 11 tally checks + run_all_checks() + shared helpers
│   ├── edit_checks.py            "Re-run checks on my edits" (text check of analyst edits)
│   └── check_explanations.py     plain words for each check name (Step 8C)
│
├── report_template/
│   ├── full_report_v1.json       the 8 sections, risk ratings, the 5 fixed actions
│   ├── report_full_v1.html       the report's look (Jinja layout)
│   └── short_note_v1.json        rules for the 2-page note
│
├── prompts/
│   ├── report_prompt.txt         drafting prompt (version v3)
│   └── fix_prompt.txt            "fix these exact errors" prompt (version fix-v1)
│
├── data/
│   ├── cases/A-1001..A-1008.json 8 dummy cases (5 normal, 3 deliberately broken)
│   ├── expected/A-1001..A-1008.json  the answer key for each case
│   ├── knowledge/GL-01..GL-04.md 4 fake guidelines;  PR-01..PR-03.md  3 fake past reports
│   ├── fraud_poc.db              the SQLite database (generated)
│   ├── backups/                  copies of the database made before data clean-ups (not in git)
│   └── chroma/                   the ChromaDB store (generated, not in git)
│
├── runs/                         one folder per model run (generated, not in git)
├── test_results/                 saved outputs of the Phase 4 test runs
├── tests/                        17 test files, 352 tests (fake model, fake embeddings, temp database)
│   ├── conftest.py               shared setup: temporary database, empty guidance store
│   ├── test_collector.py  test_timeline.py  test_prompt_builder.py  test_model_client.py
│   ├── test_generator.py  test_checks.py  test_loop.py  test_web.py  test_renderer.py
│   ├── test_metrics.py  test_exporter.py  test_vector_store.py  test_guidance_checks.py
│   ├── test_check_catching.py  test_failure_behaviour.py  (Phase 4)
│   ├── test_step8a.py  test_step8c.py  (Steps 8A–8C)
│   └── phase4/                   scripts run against the real app (flow & security, compliance, e2e)
│
└── docs/                         00-progress-log.md and one file per SDLC phase (01..06)
```
(`.gitkeep` files are empty placeholders that keep folders in Git.)

### 2.3 Final database (SQLite, `data/fraud_poc.db`, 10 tables)
General rules:
- Times are text in the form `YYYY-MM-DDTHH:MM:SS`.
- Yes/no values are `1`/`0`.
- Amounts are always positive, with a separate `currency`.
- ID formats: alerts `A-1001`, customers `CUS-0001`, transactions `TXN-0101`, logs `LOG-0101`, KYC `KYC-0001`, devices `DEV-0101`, reports `RPT-0001`. Case N uses `TXN-0Nxx`, `LOG-0Nxx` and `DEV-0Nxx`.
- `REFERENCES` links are enforced (`PRAGMA foreign_keys = ON`).

| Table | Columns | Why it exists |
|---|---|---|
| `customers` | customer_id (PK), full_name, date_of_birth, account_number, account_type, account_opened_on, address, phone, email | Who the case is about; names and IDs are checked against it. |
| `alerts` | alert_id (PK), customer_id, alert_type, alert_reason, risk_score, raised_at, status (`open` / `filed` / `closed`), source_system | The starting point. Also holds earlier alerts (A-0901, A-0902, status `closed`). Two **triggers** refuse `filed` unless the alert has an approved report (Step 8A). |
| `transactions` | txn_id (PK), alert_id, customer_id, account_number, txn_time, amount, currency, direction (`debit`/`credit`), channel, counterparty_name, counterparty_account, description, balance_after (may be empty), **flagged_by_alert** (1 = the fraud system put it in the alert) | The money movements; totals are re-calculated from this. |
| `kyc_aml` | kyc_id (PK), alert_id, customer_id, kyc_status, kyc_last_updated, id_document_type, id_document_number (masked), risk_category, pep_flag, sanctions_hit, aml_notes, checked_at | Identity and risk background. |
| `devices_logs` | log_id (PK), alert_id, customer_id, event_time, event_type, device_id, device_type (`android`/`ios`/`web`/`atm`), ip_address, location_city, location_country, outcome (`success`/`fail`), details | Device, IP, location and audit events for the timeline. |
| `reports` | report_id (PK), alert_id, version, report_type, status, report_json, report_text, **sections_json**, template_version, prompt_version, created_at, updated_at, **final_risk_rating**, **final_action**, **decision_reason**, approved_by, approved_at, filed_at | One row per generated report: the claims (`report_json`), the current section text (`sections_json`), and the analyst's decisions. Status: `generating` → `draft` / `needs_manual_attention` / `error` → `in_review` → `approved` / `rejected` → `filed`. **Not used:** `report_text` is never written (replaced by `sections_json`), and `report_type` is always `full` (the short note is built at export time and not stored). |
| `analyst_feedback` | feedback_id (PK), report_id, alert_id, analyst_name, section (or `whole_report` for a rejection), original_text, edited_text, reason, category (`wrong_figure` / `missing_detail` / `wording` / `format` / `other`), created_at | Loop B: what the analyst changed, and why. |
| `loop_runs` | run_id (PK), report_id, alert_id, attempt_no (1–3), checks_passed, checks_failed, errors_json, model_name, prompt_version, result (`passed` / `retry` / `needs_manual_attention` / `model_error`), started_at, finished_at, **duration_seconds** | Loop A: every attempt, for the audit trail and the metrics. |
| `users` | user_id (PK), username (unique), full_name, role (`analyst` / `compliance_head` / `admin`), password_hash, created_at | Login and roles. Passwords are stored only as hashes. |
| `audit_log` | audit_id (PK), created_at, username, action, target, details | Who did what, and when. Actions: `login`, `login_failed`, `logout`, `generate_report`, `edit_section`, `recheck_edits`, `approve_report`, `reject_report`, `file_report`, `export_report`, `view_metrics`; since Step 8A also `generate_refused`, `view_audit_log` and `mark_interrupted`. |

How the tables connect: `customers ──< alerts ──< transactions / kyc_aml / devices_logs / reports ──< analyst_feedback / loop_runs` (`──<` means "one to many"). `users` and `audit_log` stand alone, linked by username.

### 2.4 Where SQL is used and where ChromaDB is used
| | SQL (SQLite) | ChromaDB |
|---|---|---|
| **Holds** | All case data (alerts, customers, transactions, KYC/AML, devices and logs), plus reports, feedback, loop runs, users and the audit log | Only text documents: 4 fake guidelines (GL-01…GL-04) and 3 fake past reports (PR-01…PR-03), split into 35 chunks |
| **Used by** | `collector.py` (filtered by `alert_id` **and** `customer_id`), the checks, the web app, metrics, export | `vector_store.py` only (all ChromaDB code is in that one file) |
| **Used for** | **Every case fact.** Every `source_id` must be a record of this case. | **Wording, structure and reporting rules only.** It goes into a labelled GUIDANCE part of the prompt and may be cited in `guidance_ids`, never in `source_ids`. |
| **Search** | Exact: `WHERE alert_id = ? AND customer_id = ?` | By meaning, with local embeddings (all-MiniLM-L6-v2). Matches farther than distance 0.60 are dropped, so an unrelated question returns nothing. |
| **If missing** | The app cannot work | The report is still generated; the prompt says "No guidance available" |

Why the split: case data in a search-by-meaning store could return a *similar* customer's record, which is exactly the A-1003/A-1008 look-alike risk. SQL returns exactly one case.

### 2.5 Final report template and section order
The template is `report_template/full_report_v1.json` (version v1), and the layout is `report_template/report_full_v1.html`.

| # | Section ID | Contents | Written by |
|---|---|---|---|
| 1 | `case_summary` | Alert ID, type, time raised, customer name and ID, account, flagged count and totals per currency and direction | Model (checked) |
| 2 | `customer_profile_kyc` | KYC status, last update, ID document, risk category | Model (checked) |
| 3 | `transaction_timeline` | Flagged transactions and related account events, earliest first | Model (checked) |
| 4 | `device_ip_location` | Devices, places, failed attempts, the login linked to each flagged debit (or "data not available") | Model (checked) |
| 5 | `aml_flags_earlier_alerts` | PEP, sanctions, AML notes, earlier alerts of the **same** customer (the only place they may be cited) | Model (checked) |
| 6 | `findings_risk_rating` | Findings as checked facts, plus the **suggested** risk rating | Model suggests, analyst decides |
| 7 | `recommended_action` | The **suggested** action (one of 5 fixed actions) and its reason, from the `suggestions` block | Model suggests, analyst decides |
| 8 | `evidence_references` | Every cited record with a one-line description, plus the guidance used (labelled "not evidence") | **Code** (renderer.py) |

The 5 fixed actions:
1. Close: no suspicious activity confirmed
2. Continue monitoring the account
3. Contact the customer to confirm the activity
4. Restrict or freeze the account, pending review
5. Escalate to the AML/compliance team (possible suspicious transaction report)

**The 2-page investigation note** (`report_template/short_note_v1.json`, built by `app/short_note.py` at export time, with **no model call**). It has the same 8 sections in the same order, made by **picking lines** from the full report's current text:

| Section | Rule |
|---|---|
| Case summary | All lines |
| Profile / KYC | First 4 lines |
| Timeline | Up to 10 lines about flagged transactions, key account events or failed attempts, then "(N more line(s) in the full report.)" |
| Device / IP / location | Up to 6 lines: failed attempts, "data not available", or a device other than the first one seen |
| AML / earlier alerts | First 4 lines |
| Findings | First 3 lines, plus the suggested-rating line |
| Recommended action | All lines |
| Evidence references | One line listing the source IDs the note uses |

Sections the analyst edited are kept in full. The note fits on 2 pages for all 8 cases (tested).

### 2.6 Final claim format (what the model must return)
```json
{
  "alert_id": "A-1001",
  "report_type": "full",
  "template_version": "v1",
  "sections": [
    { "section_id": "transaction_timeline",
      "claims": [
        { "claim_id": "C7",
          "text": "On 2026-11-28 at 09:25, 20,000.00 INR was debited via UPI to Kiran Traders.",
          "type": "amount",
          "value": {"amount": 20000.00, "currency": "INR"},
          "source_ids": ["TXN-0105"],
          "scope": {"table": "transactions", "flagged_by_alert": 1,
                    "from": "2026-11-28T09:25:00", "to": "2026-11-28T09:25:00"},
          "guidance_ids": ["GL-02"] } ] } ],
  "suggestions": {
    "risk_rating": "low | medium | high",
    "recommended_action": "<exactly one of the 5 fixed actions>",
    "reason": "<based only on the claims>",
    "based_on_claim_ids": ["C3", "C7"] }
}
```
| Field | Required | Meaning |
|---|---|---|
| `claim_id` | yes | `C1`, `C2` … unique in the report |
| `text` | yes | One sentence. Any number or time in it must equal `value`. |
| `type` | yes | `count`, `amount`, `event`, `time` or `identity` |
| `value` | yes | count: `3`; amount: `{"amount", "currency"}`; event: `{"event_type", "time"}`; time: `"YYYY-MM-DDTHH:MM:SS"`; identity: `{"field", "value"}` |
| `source_ids` | yes | IDs of **this case's** records. It may be empty only for a count of 0. Never a GL/PR ID. |
| `scope` | for count/amount | Which records were counted. Allowed keys: transactions → `flagged_by_alert`, `direction`, `currency`, `channel`, `from`, `to`; devices_logs → `event_type`, `outcome`, `from`, `to`; alerts (earlier alerts) → `customer_id`, `before`; kyc_aml → none. |
| `guidance_ids` | optional | Guidance documents followed **for wording only**. Never evidence. |

Claims cover sections 1–6 only. Section 7 comes from `suggestions`, and section 8 is built by code.

### 2.7 Final tally checks and the retry rule
All 11 checks are plain Python in `checks/report_checks.py`. No model is involved. Each error is exact, e.g. *"C6: Total wrong: report says 59,499.00 INR, actual 49,499.00 INR (sources TXN-0105, TXN-0106, TXN-0107, TXN-0108)."*

| # | Check | Confirms |
|---|---|---|
| 0 | `format` | The JSON has the right shape: fields, types, unique IDs, scope on counts and amounts, `guidance_ids` is a list. Bad claims are skipped by the other checks. |
| 1 | `source_exists` | Every source ID exists in the database. |
| 2 | `numbers_match` | The scope is re-run on the data; the source IDs equal that set; the count, total and currency match; the number in the text equals the value; currencies are never mixed. |
| 3 | `dates_times_match` | The time equals the source record's time, and the text shows the same date and time. |
| 4 | `timeline_order` | Timeline claims are earliest first (event/time claims, and single-record amount/count claims with from/to). |
| 5 | `same_case_only` | Every source belongs to this alert and customer; earlier alerts are allowed only in section 5. |
| 6 | `names_ids_match` | Names, accounts, IDs and event types match exactly; no other customer's name or account appears. |
| 7 | `sections_complete` | Sections 1–6 are present, in order and not empty; no claims in sections 7–8; a valid `suggestions` block. |
| 8 | `data_not_available` | "data not available" is used only where the collector found a gap; no transaction is linked to a login the collector couldn't match. |
| 9 | `guidance_use` | No GL/PR document in `source_ids`; `guidance_ids` names real documents. |
| 10 | `past_report_copy` | No name, and no figure (100 or more, or with decimals), that appears only in a past report. |

**The retry rule (Loop A, `app/loop.py`):**
- At most **3 attempts**: a draft first (prompt v3), then fixes (fix-v1) carrying the exact errors and the previous report.
- **No errors** → `passed` (report status `draft`).
- **Errors after attempt 3** → `needs_manual_attention`, with the errors kept and shown in a red box on the review screen. Never forced to pass.
- **A reply that isn't valid JSON** counts as a failed attempt, recorded as a `format` error.
- **A model error** (no key, no internet, rate limit) stops at once with status `error`.

### 2.8 How the three loops work in the finished app
- **Loop A (checks and retries):** described in 2.7. Every attempt is stored in `loop_runs` (results, errors, time) and in `runs/…/attempt_N/` (the prompt, raw reply, claims, `checks.json`, plus `guidance.json`).
- **Loop B (analyst feedback):**
  - Every section edit (category + reason) and every rejection (category + required reason) is saved in `analyst_feedback`, with the text before and after.
  - `app/show_feedback.py` and the metrics page ("analyst edit rate", "sections edited most") show the patterns.
  - **People** then improve the prompt, the template, the checks or the guideline documents, and raise the version number. Nothing changes automatically, and the model is never trained.
- **Build loop (dummy and broken cases):**
  - 8 dummy cases: 5 normal, plus 3 broken ones (A-1006 missing data, A-1007 mis-total trap, A-1008 look-alike customer).
  - Each has an answer key in `data/expected/`.
  - 352 automatic tests (213 at the end of Step 10) compare the collector, timeline and checks with the answer keys, break reports on purpose (wrong totals, borrowed records, invented values, copied figures), and confirm each break is caught.
  - `run_loop.py --tamper` demonstrates a catch and a fix.
  - The metrics page measures first-time failure, average tries, manual-attention count, which checks fail, time to draft, edit rate, and approved vs rejected.

### 2.9 Final screens
| Screen | Who | What it does |
|---|---|---|
| **Login** (`/login`) | Everyone | Username and password. Every other page redirects here if you aren't logged in. Failed logins are audited. |
| **Alert list** (`/`) | All roles | Lists every alert with its customer, type, time raised, status and reports. **Search** (alert ID or name) and **filters** (status, fraud type). Working reports first; failed tries folded under "N failed tries". A short red **reason line** under rejected, needs-manual-attention and not-generated reports (Step 8C). **Generate report** (analyst only, open alerts only) runs Loop A and then shows PASSED (draft), NEEDS MANUAL ATTENTION or ERROR. |
| **Case page** (`/alerts/<alert_id>`) | All roles | Read-only: alert, customer, KYC/AML, flagged transactions and timeline for this alert only. Opening it never generates anything. Generate button for the analyst; asks first if a draft already exists (Step 8A). |
| **Review screen** (`/review/<report_id>`) | All roles view; the **analyst** acts | **Left:** the draft by section, each statement with clickable source-ID chips, and a "DRAFT - NOT APPROVED" banner until approval. **Right:** the evidence of **this alert only** (alert, customer, KYC, transactions, logs, earlier alerts, data gaps, timeline); clicking a chip shows the original record. **Top:** a red box with the failed checks in plain words (plus the check name and exact error) when the status is `needs_manual_attention` or `error`; for a rejected report, a red box "REJECTED by <analyst> on <time>" with the category and reason (Step 8C). **Actions (analyst only):** edit a section (category + reason; the section is then labelled "analyst's own text, not re-checked"), re-run checks on edits, reject (reason required), approve (own risk rating + action; a tick for failed reports), file (only after approval). |
| **Export** (links on the review screen) | All roles | Full report or 2-page note, as **PDF** or **Word**, in template order, with case details and source IDs. "DRAFT - NOT APPROVED" on **every page** until approved; then "Approved by <name> (<username>) on <time>". Every export is audited. |
| **Metrics** (`/metrics`) | **Compliance head and admin only** | The numbers from 2.8, each with a plain-English line and simple CSS bars. "No data yet" when there's nothing to calculate. |
| **Audit log** (`/audit`) | **Admin only** | The who/what/when list from `audit_log` (Step 8A). |

### 2.10 Security and control rules
| Rule | How it is enforced | Where |
|---|---|---|
| Only logged-in users see anything | Every route except login redirects to login | `web.py` (`require_login_and_token`) |
| Roles | `analyst`: generate, edit, re-check, reject, approve, file, export, view. `compliance_head` and `admin`: view, export, metrics (read-only notice shown). `admin` only: audit log page. Checked on the server, not only by hiding buttons (403). | `web.py` (`analyst_only`, metrics and audit checks) |
| Hashed passwords | Only a werkzeug password hash is stored, never the password | `users.py` |
| Form protection | A secret token on every form (CSRF); a missing or wrong token gets a 400 | `web.py` |
| Signed login cookie | `FLASK_SECRET_KEY` from `.env` (a placeholder or missing key gets a random one) | `web.py` |
| Audit log | Who/what/when for login, failed login, logout, generate, edit, re-check, approve, reject, file, export, view metrics | `audit.py`, `web.py` |
| **Nothing is approved by the AI** | The loop can only set `draft` / `needs_manual_attention` / `error`. `approved` is set in one place: the analyst's Approve action. | `loop.py`, `web.py` |
| Analyst decides rating and action | Approval is refused until the analyst picks both; the model's values are labelled "suggestion" | `web.py`, `renderer.py` |
| Failed reports need an explicit human check | A `needs_manual_attention` report needs the "I have checked the errors manually" tick | `web.py` |
| Filing only after approval | File is refused unless the status is `approved`; two SQLite **triggers** also refuse an alert's `filed` status without an approved report (Step 8A) | `web.py`, `db_setup.py` |
| Reports only for open alerts | Generate is refused (409) for closed or filed alerts and audit-logged (Step 8B) | `web.py` |
| One run per alert at a time | A second Generate while one is running is refused (409); a failed run keeps no empty report (Step 8A) | `web.py`, `generate.js` |
| Interrupted runs | Reports stuck on `generating` when the app starts are marked `error` ("interrupted") | `web.py` |
| Safe display of text | Jinja2 escapes all text, so a `<script>` typed in a reason is shown as text (tested in Step 8C) | templates |
| DRAFT mark | On screen and on every exported page until approved | `report_full_v1.html`, `exporter.py` |
| One alert per screen | The review screen and export load evidence with `collect_case()` for the report's own alert | `web.py`, `exporter.py` |
| Never guess | Gaps marked "data not available"; invalid JSON is never repaired beyond removing code fences; checks never "fix" values | `collector.py`, `generator.py`, `checks/` |
| Secrets | API key and secret key only in `.env` (not in code or Git); the key is never printed | `model_client.py`, `.gitignore` |
| No data sent for telemetry | ChromaDB telemetry off; local embeddings | `vector_store.py` |

### 2.11 Changes since the original design
| # | What changed | Step | Why |
|---|---|---|---|
| 1 | Alert IDs became `A-1001` (not `ALT-0001`); ID rules written down | 3 | To match the user's example, and keep IDs unique and readable per case. |
| 2 | `transactions.flagged_by_alert` added | 3 | The app must not decide what is suspicious; the fraud system's flag is read instead. |
| 3 | `balance_after` may be empty; `device_type` gained `atm` | 3 | The dummy cases needed a USD payment and an ATM withdrawal. |
| 4 | Earlier alerts stored in `alerts` (A-0901, A-0902) | 3 | Report section 5 needed something real to find. |
| 5 | Collector marks gaps "data not available" and adds `matching_log_id` | 4 | Never guess; link each flagged debit to the login that explains it. |
| 6 | `suggestions` block; claims for sections 1–6 only; section 8 built by code | 5 | A rating and an action are suggestions, not facts; a list of cited IDs is best built by code. |
| 7 | Template and prompts in their own versioned files (prompt v1 → v3, fix-v1) | 5–9 | Loop B needs them easy to change and traceable per run. |
| 8 | Checks grew from 7 to 11 (`format`, `data_not_available`, `guidance_use`, `past_report_copy`) | 6, 9 | To catch broken JSON, invented gaps, guidance used as evidence, and copying from past reports. |
| 9 | The numbers and dates checks also compare the **text** with the value | 6 | The analyst reads the text, so a sentence that disagrees is a real error. |
| 10 | Timeline order covers single-record amount/count claims with from/to | 6 | Totals have no single time and must not be ordered. |
| 11 | Scope keys defined per table (`outcome` added for logs) | 6 | So the scope can be re-run exactly. |
| 12 | Model errors stop the loop (status `error`); invalid JSON counts as an attempt | 6 | Retrying can't fix a missing key; an unreadable reply can be fixed. |
| 13 | New statuses: `reports` → `generating`, `error`, `in_review`; `loop_runs` → `model_error` | 6–7 | To show exactly where a report is. |
| 14 | `loop_runs.duration_seconds` added | 6 | The user asked to log the time taken. |
| 15 | Fake model and offline mode | 6–7 | Tests and demos without a key or cost. |
| 16 | New tables `users` and `audit_log` | 7 | Login with roles, and who/what/when accountability. |
| 17 | `reports.sections_json` added; `report_text` is not used | 7 | Section-by-section editing needed per-section text plus an "edited" flag. |
| 18 | Feedback categories changed to wrong figure / missing detail / wording / format / other | 7 | The user's list. |
| 19 | Rejections saved in `analyst_feedback` as section `whole_report` | 7 | One place for all Loop B data. |
| 20 | "Re-run checks on my edits" is a text check (`checks/edit_checks.py`) | 7 | Free text isn't structured claims, so the claim checks can't run on it. |
| 21 | Only the analyst role approves, choosing their own rating and action; failed reports need a tick | 7 | A human decides; nothing passes by default. |
| 22 | Form tokens and a signed cookie | 7 | Basic web safety. |
| 23 | Review screen: actions in separate panels, export links added; metrics page built differently from the sketch | 7–8 | Simpler layout. **Not built** from the original metrics sketch: the "broken test cases caught" and "results by prompt version" panels (see Known limits in 03-development.md). |
| 24 | The 2-page note is built by code from the full report (no model run, not stored; `report_type` always `full`) | 8 | So the note can never contain new, unchecked text. |
| 25 | "Time per report" is measured from Generate to draft ready | 8 | There is no "alert opened" time, and the dummy alerts were raised days earlier. |
| 26 | ChromaDB documents in `data/knowledge/`, store in `data/chroma/`; the root `knowledge/` folder removed | 9 | The user chose `data/knowledge/`. |
| 27 | New optional claim field `guidance_ids` | 9 | To show which guideline shaped the wording, without it counting as evidence. |
| 28 | Each run records the guidance used (`guidance.json`, `meta.json`) | 9 | To trace quality changes back to guidance changes. |
| 29 | Retry on 429/503 and short internet drops; optional backup model `GEMINI_FALLBACK_MODEL`; each attempt records the model that answered | 11 (F-9, F-16, F-17) | Google's servers were often busy during real runs. |
| 30 | Daily-quota errors are not retried; the message says when the quota resets | 11 (F-18) | Retrying can't help until the quota resets. |
| 31 | Alert list shows every report, working ones first, failed tries folded | 11 (F-13, F-19) | Older good drafts were hidden; failed tries cluttered the list. |
| 32 | Reports stuck on `generating` are marked interrupted at start-up; read-only notice for compliance/admin | 11 (F-14, F-15) | Found in the compliance-head walk-through. |
| 33 | Case page, Generate guard (409, no empty report, "draft exists" question), search and filters, admin audit log page | 8A | Design items checked against the build. |
| 34 | Alert status `closed` for A-0901/A-0902; SQLite triggers for the "filed" rule | 8A | They were closed before this app; the database itself now guards filing. |
| 35 | Generate only for open alerts | 8B | A closed alert has no evidence in the app, so a report could only fail (O-12). |
| 36 | Plain-words failure and rejection reasons (`checks/check_explanations.py`, reason lines, REJECTED box) | 8C | The analyst couldn't easily see why a report failed or was rejected. |

## 3. Why we did it this way
- **SQL for case facts, ChromaDB only for wording:** exact filtering by alert and customer is the only safe way to keep cases apart, and a search by meaning could return a look-alike.
- **Checks in plain code, apart from the app:** code gives the same answer every time and can be tested; a separate folder makes the safety net easy to review.
- **Claims with source IDs, values and scopes:** a free sentence can't be verified; a typed claim with its records and scope can be recalculated.
- **Max 3 attempts, then a human:** more tries rarely help, and a visible "needs manual attention" is safer than a forced pass.
- **Human approval in one place only:** if `approved` can be set in just one code path, it's easy to prove the AI never approves.
- **Feedback reported, not applied:** people decide what to change, and every change is versioned and measurable.
- **Rewriting this file "as built":** a design that no longer matches the code misleads the next reader. The changes table keeps the history honest.

## 4. Files created or changed
| File | What it does |
|---|---|
| `docs/02-design.md` | This file: the final, as-built design, plus "Changes since the original design" (rewritten in Step 10, updated 2026-12-16 for Steps 8A–8C). |
| (Steps 1–9) | Every file listed in section 2.2. Their history is in `docs/03-development.md` and `docs/00-progress-log.md`. |

## 5. How the loop engineering is used in this phase
The design builds all three loops into the structure of the app:
- **Loop A:** the claim format (2.6) is what makes checking possible, the 11 checks and the retry rule (2.7) do the checking, and `loop_runs` records it.
- **Loop B:** `analyst_feedback`, the required category and reason, `show_feedback.py`, and the versioned prompt, template and guideline files.
- **The build loop:** dummy and broken cases with answer keys, 352 tests, tamper mode, and the metrics page.

See 2.8 for how they run in the finished app.

## 6. How to run or test it
```powershell
cd C:\Users\banty\OneDrive\Desktop\fraud-report-generator
# See the real tables and columns (should match 2.3):
.\.venv\Scripts\python -c "import sqlite3; c=sqlite3.connect('data/fraud_poc.db'); t=[n for (n,) in c.execute('SELECT name FROM sqlite_master WHERE type=?', ('table',))]; [print(n, [r[1] for r in c.execute(f'PRAGMA table_info({n})')]) for n in t if not n.startswith('sqlite_')]"
# Run every test (should say 352 passed):
.\.venv\Scripts\python -m pytest -q
# Start the app (offline model, no key needed):
$env:MODEL_PROVIDER = "offline"
.\.venv\Scripts\python app/web.py
```

## 7. Words I should know
| Word | Meaning |
|---|---|
| **As-built design** | A design document updated to describe what was really built. |
| **Flow** | The order of steps data goes through in the app. |
| **Table / column / primary key (PK)** | A table is like a sheet; columns are its headings; the PK is the unique ID of each row. |
| **One to many (`──<`)** | One row links to many rows in another table (one alert → many transactions). |
| **Foreign key / `REFERENCES`** | A rule that a column must point to an existing row in another table. |
| **Claim / source ID / scope** | One checkable fact / the ID of the record it comes from / which records a count or total covers. |
| **guidance_ids** | Guidance documents followed for wording, kept separate from evidence. |
| **Tally check** | Code that recalculates a fact from the records and compares it with the claim. |
| **Loop A / Loop B / build loop** | Checks and retries / analyst feedback / testing with dummy and broken cases. |
| **Vector database (ChromaDB) / embedding** | A store that finds text by meaning / the numbers that represent a text's meaning. |
| **Role** | What a user may do: analyst, compliance head or admin. |
| **Password hash** | A one-way fingerprint of a password; the password itself is never stored. |
| **CSRF token** | A hidden secret in each form so other websites can't submit it as you. |
| **Audit log** | A permanent who/what/when record. |
| **DRAFT mark** | "DRAFT - NOT APPROVED" on screen and on every exported page until an analyst approves. |
| **Trigger** | A rule stored inside the database that runs by itself before a change and can refuse it. |
| **Backup (fallback) model** | A second Gemini model used once when the main one is busy or too slow. |

## 8. What comes next
Development and the Phase 4 test cycles are done (see `docs/04-testing.md`), and Steps 8A–8C were added after that. The next phases are **Phase 5 (Deployment)** and **Phase 6 (Maintenance)**. Open items are listed under "Known limits" in `docs/03-development.md`.
