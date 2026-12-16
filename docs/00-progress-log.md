# Progress Log

Every finished step gets a short entry here, with the newest entry at the bottom.

---

## 2026-12-01: Step 1, project setup and documentation (Phase 2: Design)
- Created the folder structure: `app/`, `app/templates/`, `app/static/`, `report_template/`, `checks/`, `prompts/`, `data/`, `tests/`, `knowledge/`, `docs/`.
- Added `README.md`, which explains each folder.
- Added `CLAUDE.md`, which holds the project context and rules so the assistant remembers them in every session.
- Wrote `docs/01-requirements.md` in full: functional, non-functional, data, loop engineering and acceptance criteria.
- Wrote `docs/02-design.md` in full: the flow, the folder structure and 8 SQLite tables with their columns.
- Created `docs/03` to `docs/06` with headings only ("Not started yet").
- No app code written yet.
- **Next:** review the design together, then start Phase 3 (Development) with the database setup and dummy data.

## 2026-12-01: Step 2, report template, claim format and screen sketches (Phase 2: Design)
- `docs/02-design.md` section 2.5: the full report template with 8 sections (data and source table for each) and the short 2-page note version.
- Section 2.6: the exact JSON claim format, the 5 claim types, examples, and which check verifies each type. Added an optional `scope` field so totals and counts can be proved complete.
- Section 2.7: text sketches of the alert intake page, the analyst review screen and the metrics page.
- Design decisions: the model only *suggests* the risk rating and the action (the analyst decides); earlier alerts for the same customer are allowed in section 5 only; evidence references are built by code.
- `reports` table: added `report_type`, `final_risk_rating`, `final_action`, `decision_reason`, and the `rejected` status.
- `docs/01-requirements.md` section 2.4: updated to the same 8 sections so both docs agree.
- No app code written.
- **Next:** review the design, then start Phase 3 (Development) with the database setup and dummy data.

## 2026-12-01: Step 3, database and dummy data (Phase 3: Development)
- `app/db_setup.py`: creates `data/fraud_poc.db` with the 8 tables.
- `data/cases/`: 8 dummy cases. There are 5 normal ones (stolen phone, phishing, account takeover, card-not-present, mule) and 3 broken ones (missing data, mis-total trap, look-alike customer), plus 2 earlier alerts.
- `data/expected/`: one answer-key file per case, double-checked with a one-off script (0 problems).
- `app/load_dummy_data.py` (fills the database) and `app/view_case.py` (prints one case).
- Design updates: alert IDs are now `A-1001`, and `transactions.flagged_by_alert` was added (set by the fraud system, only read by us).
- Tested: the loader gives alerts 10, customers 8, transactions 60, kyc_aml 8, devices_logs 39. The viewer works for normal cases and for a wrong ID.
- **Next:** the evidence collector (SQL queries by alert ID, plus the timeline).

## 2026-12-01: Step 4, evidence collector and timeline builder (Phase 3: Development)
- `app/collector.py`: `collect_case(alert_id)` uses plain SQL filtered by alert ID **and** customer ID, plus a safety re-check.
  - It returns the alert, customer, KYC/AML, flagged transactions, normal transactions, logs, earlier alerts and `data_gaps`.
  - Missing values are marked "data not available", and a wrong alert ID gives a clear error.
- Each flagged debit is linked to its matching login/access log (60-minute window, no logout in between). Only A-1006's TXN-0606 has no match.
- `app/timeline.py`: `build_timeline(case)` gives one list sorted by time, then by source ID (so the order is repeatable).
- `app/run_collector.py`: prints the evidence, gaps and timeline for one alert.
- Tests: `tests/test_collector.py` and `tests/test_timeline.py` run on a temporary database. **75 passed.**
- Set up `.venv` and `requirements.txt` (pytest 8.3.4). `db_setup.get_connection()` now takes an optional path, and the loader logic moved into `load_all_cases()`.
- **Next:** report template file and tally checks (tested with hand-written claims before connecting Gemini).

## 2026-12-01: Step 5, model call, prompt builder and report generator (Phase 3: Development)
- `app/model_client.py`: the only file that calls a model.
  - `generate_text(prompt)` calls Gemini by plain web request, with settings from `.env`, temperature 0 and JSON output.
  - It gives plain errors for: no key, no internet, timeout, bad key, wrong model, rate limit, server error, blocked or empty reply. The key is never shown.
  - Ollama is a placeholder for now.
- `report_template/full_report_v1.json` (8 sections, ratings, 5 actions) and `prompts/report_prompt.txt` (9 rules, including use only the data provided, "data not available", cite real source IDs, and never state the cause).
- `app/prompt_builder.py` fills the prompt.
- `app/generator.py` runs collect → timeline → prompt → model → parse (removing code fences is the only repair; otherwise a clear error). It saves each run in `runs/<alert>/<time>/` and does not check the claims yet.
- `app/run_generator.py` prints the claims grouped by section.
- Added `.env.example`, `.gitignore`, and the `python-dotenv` and `requests` libraries. Design 2.6 now has the `suggestions` block.
- Tests: 29 new tests with fake model replies, **104 passed** in total. Checked that a real run without `.env` gives a clear message.
- **Next:** Step 6, the tally checks.

## 2026-12-01: Step 6, tally checks and retry loop (Loop A) (Phase 3: Development)
- `checks/report_checks.py` has 9 plain-Python checks: format, source exists, numbers match, dates/times match, timeline order, same case only, names/IDs match, sections complete, "data not available" only where data is missing.
  - It also has `run_all_checks()`.
  - Every error is exact, e.g. "C6: Total wrong: report says 59,499.00 INR, actual 49,499.00 INR (sources …)".
- `app/loop.py`: `run_report_loop(alert_id)` drafts, checks and sends the exact errors back with `prompts/fix_prompt.txt`, max 3 attempts.
  - It ends as `passed` (saved as a draft), `needs_manual_attention` (failed checks kept) or `error` (model unreachable, stops at once).
  - Every attempt is logged in `loop_runs` (now with `duration_seconds`) and in `runs/…/attempt_N/`.
- `app/fake_model.py` (rules, not AI) and `app/run_loop.py` (`--tamper`, `--offline`).
  - The offline tamper demo works: the changed total is caught on attempt 1 and fixed on attempt 2.
  - Without `.env`, it gives a clear model error.
- Tests: 41 new, **145 passed**. The fake model's correct reports pass every check for all 8 cases.
- Database needs a reload (`load_dummy_data.py`) because of the new column.
- **Next:** Step 7, web screens, report renderer and analyst feedback (Loop B).

## 2026-12-01: Step 7, web screens, renderer and analyst feedback (Loop B) (Phase 3: Development)
- `app/web.py` is the Flask app:
  - login with roles (demo users with hashed passwords in the new `users` table)
  - alert intake with **Generate report**, which runs the loop and shows passed / needs manual attention / error
  - a review screen with the draft on the left (clickable source IDs) and **this alert's** evidence on the right, a warning box listing failed checks, and a DRAFT mark until approval
- Actions are for the analyst only:
  - edit by section (category + reason, labelled "not re-checked")
  - "Re-run checks on my edits" (`checks/edit_checks.py`)
  - reject (reason required)
  - approve (needs the analyst's own rating and action, plus a tick for failed reports)
  - file (only after approval)
- `app/renderer.py` and the separate layout file `report_template/report_full_v1.html`. Section 8 is built by code.
- Loop B: every edit and rejection goes into `analyst_feedback` (before, after, category, reason, analyst, time). `app/show_feedback.py` groups them and only reports.
- `audit_log` table and `app/audit.py`: who/what/when for logins, generation, edits, re-checks, approvals, rejections and filing.
- Basic web safety: form tokens (a test caught and fixed a gap where a missing token was accepted) and a signed cookie (`FLASK_SECRET_KEY`). `MODEL_PROVIDER=offline` gives a key-free web demo.
- Tests: 27 new, **172 passed**. Smoke-tested the real server in offline mode.
- **Next:** Step 8, metrics page and PDF/Word export.

## 2026-12-01: Step 8, metrics page and PDF/Word export (Phase 3: Development)
- `app/metrics.py` calculates, from `loop_runs`, `reports` and `analyst_feedback` only:
  - first-time failure rate
  - average tries and the needs-manual-attention count
  - check failures per check
  - time from Generate to draft ready
  - analyst edit rate and edits per section
  - approved vs rejected vs waiting

  It shows "no data yet" when a number can't be calculated, and keeps model-error runs out of the check numbers.
- `/metrics` page for the compliance head and admin only, with tables, CSS bars and one plain-words line per number.
- `app/exporter.py` exports the full report and the 2-page note as PDF (reportlab) and Word (python-docx), in template order, with case details and source IDs.
  - **Draft:** "DRAFT - NOT APPROVED" on every page.
  - **Approved:** the approver's name and time.
  - Every export is audit-logged.
- `app/short_note.py` and `report_template/short_note_v1.json` build the 2-page note by picking lines from the full report (no model call, nothing new). Design 2.5 was updated to match.
- Tests: 22 new, **194 passed**. They prove the note fits on 2 pages for all 8 cases and the DRAFT mark appears on every PDF page. Added `reportlab`, `python-docx`, `pypdf` (tests only); updated `requests` to 2.34.2.
- **Next:** to be decided. Options: ChromaDB (guidelines and past reports), the Ollama option, a real Gemini run on all 8 cases, or Phase 4 (Testing).

## 2026-12-01: Step 9, ChromaDB for guidelines and past reports (Phase 3: Development)
- `data/knowledge/` holds 4 fake guidelines (GL-01…GL-04) and 3 fake past reports (PR-01…PR-03, style only, made-up names and figures). Each has a header with ID, type, title and names.
- `app/vector_store.py` holds ALL ChromaDB code:
  - `ingest_documents()`: 35 chunks with `doc_id` / `chunk_no` metadata, fresh each time
  - `search_guidance()`: returns nothing beyond a distance of 0.60
  - `guidance_for_case()`: at most 6 chunks; a missing store means "unavailable" and the report still runs
  - swappable embeddings: local all-MiniLM-L6-v2 or a fake for tests
  - telemetry off
- The 0.60 limit was chosen by measuring: good matches scored 0.29–0.56, unrelated questions 0.80 or more.
- Scripts: `app/ingest_knowledge.py` and `app/search_guidance_demo.py`.
- Prompt v3 adds a labelled GUIDANCE part (wording/structure only, NOT evidence), rules 10–12 and an optional `guidance_ids` field. Runs record the guidance they used, and section 8 lists it as "not evidence".
- Case data still comes ONLY from SQL; ChromaDB holds text documents only.
- New checks:
  - `guidance_use`: no GL/PR ID as the source of a case fact
  - `past_report_copy`: no name, and no figure of 100+ or with decimals, that appears only in a past report

  There are now 11 checks.
- Tests: 19 new (fake embeddings, no downloads), **213 passed**. Ran end to end with the real local store (A-1003: GL-01/02/03 reached the prompt; the report passed).
- First run downloads: pip packages, then the ~80 MB embedding model once (about 1.5 min here); offline after that. Pinned `chromadb==0.6.3` and `posthog==5.4.0`. Removed the empty root `knowledge/` folder.
- **Next:** to be decided. Options: the Ollama option, a real Gemini run on all 8 cases, or Phase 4 (Testing).

## 2026-12-01: Step 10, documentation brought up to date (end of Phase 3: Development)
- **No app code was changed.** Checked against the real code, the real database (10 tables, read from `data/fraud_poc.db`) and a full test run (**213 passed**).
- `docs/02-design.md` was rewritten as the **as-built design**:
  - final flow; folder structure with one line per file
  - all 10 tables and columns (`report_text` marked unused; `report_type` always `full`)
  - claim format with `guidance_ids` and `suggestions`; template and section order; the 2-page note rules
  - the 11 checks and the retry rule; the three loops; all screens and roles
  - security and control rules; SQL vs ChromaDB
  - **"Changes since the original design"**: 28 changes, each with its step and reason
- `docs/01-requirements.md` has a **status table** for FR-1–14, NFR-1–10 and AC-1–12. Done is used only where both the code and a passing test can be named:
  - FR: 13 Done, 1 Partly (FR-5: real Gemini never run)
  - NFR: 6 Done, 1 Partly (NFR-3: Ollama not built), 3 Partly by design (8, 9, 10)
  - AC: 10 Done, 2 Partly
- `docs/03-development.md` has a **"Known limits"** section, including: dummy data only, no live connections, never run with real Gemini, Ollama not built, no training by design, local development server only, demo users, audit log not tamper-proof, two metrics panels not built, exports not checked by eye.
- All 6 phase files have the 8 standard headings. `04-testing.md` got a one-line note that 213 tests already exist.
- **Development is finished.** **Next:** Phase 4 (Testing), starting with the first real Gemini run on all 8 cases.

## 2026-12-01: Step 11, Phase 4 Testing - Cycle 0 run (IN PROGRESS)
- Test plan written in `docs/04-testing.md` (groups a–g + M-1).
- **No `.env` / Gemini key on this computer**, so the 24 real-model runs (E-1…E-8 × 3) and B-1…B-3 were **NOT RUN** and are recorded as such.
- Results:
  - U-1: 213/213 passed
  - new `tests/test_check_catching.py` and `tests/test_failure_behaviour.py`: 85/85 passed (all 10 kinds of mistake caught in all 8 cases, through the whole loop)
  - C-11 tamper: 8/8
  - `tests/phase4/run_flow_and_security.py` against the running app (offline model): **17/19**
  - M-1: the metrics page equals the hand count (73%, 1.73)
- Exported PDFs checked by eye: correct.
- **2 failures, both in the new test script, not in the app:**
  - F-1: S-8 got 400 instead of 403, because the test sent an empty form token
  - F-2: S-6 found a key-shaped fake key written in the test script
- Fixes proposed, **waiting for approval (Cycle 1)**. Open issues O-1…O-5 recorded. No app code changed.
- **Next:** Cycle 1 after approval; Cycle 2 (real Gemini runs) once the key is in `.env`.

## 2026-12-01: Step 11, Phase 4 Testing - Cycle 1 (approved)
- Fixed F-1 (the token is now taken from the login page) and F-2 (the fake key no longer looks like a Google key), in `tests/phase4/run_flow_and_security.py` only. **No app code changed.**
- Re-ran everything on a fresh database:

  | Test run | Result |
  |---|---|
  | pytest | **298/298** |
  | C-11 | **8/8** |
  | flow & security | **19/19** (was 17/19) |
  | M-1 | equal (73%, 1.73) |

- Still not run: the 24 real-Gemini runs and B-1…B-3 (no `.env` key).
- **Next:** Cycle 2 once the Gemini key is in `.env`.

## 2026-12-02: Step 11, Phase 4 Testing - Cycles 2-3, real-Gemini batches 1-5, final acceptance check
- **Fixes, each approved, each followed by a full re-run:**
  - F-3/F-8/F-10: switched the model in `.env` by script (3.8 → 3.6 → 3.5-flash)
  - F-4: a 404 now shows Google's reason
  - F-5: emptied a key pasted into `.env.example`
  - F-6: timeout raised to 180 s
  - F-7: the comparer accepts a flagged-count claim with a scope
  - F-9: retry on 429/503
  - Last regression run: **pytest 304/304**, C-11 8/8, flow & security 19/19, M-1 equal.
- **Real Gemini:**
  - 25 runs recorded honestly. **10 completed: all 10 passed all 11 checks and matched the expected facts.** They covered A-1001, A-1002 and A-1003.
  - 15 were stopped by Google: 503 overload, timeouts, and then the free-tier quota of 20 requests per model per day (F-11).
- **Numbers (real model, 10 runs):**
  - first-time failure 80%
  - 1.9 tries on average
  - 0 needing manual attention
  - 103 s per report on average
  - most common first-draft failure: `names_ids_match`
- **Metrics hand-check** on the real data: the Metrics page equals the SQL hand count (8 of 9 first attempts failed; 2.0 tries).
- **Acceptance check:** 10 Met, 2 Partly met (AC-8: B-1…B-3 not run with the real model; AC-11: no second provider), 0 Not met.
- `01-requirements.md`: FR-5 and AC-12 → Done.
- **Open:**
  - O-9 prompt v4 (proposed, not applied)
  - O-10 free-tier quota
  - O-11 retry on timeout
  - B-1…B-3 and A-1004/A-1005 with the real model when the quota resets
  - delete or replace the exposed keys in AI Studio
- **Next:** finish the missing real runs on another day, then Phase 5.

## 2026-12-03: Step 11, Phase 4 Testing - Cycle 4 (compliance-head walk-through)
- New `tests/phase4/compliance_check.py`: logs in as `compliance1` against the running app on the real data and checks:
  - every page, report and export
  - the Metrics page
  - all 6 analyst-only actions (403, database unchanged)
  - an unknown report (404) and logout
- **Found and fixed** (the user asked for the changes):
  - F-13: the alert list hid older good drafts; it now shows every report
  - F-14: reports stuck on "generating" are marked "interrupted" when the app starts
  - F-15: a read-only notice for compliance and admin
  - F-12: mistakes in my own test script
- Regression run: **pytest 307/307**, C-11 8/8, flow & security 19/19, compliance check **87/87**, metrics equal the hand count.
  - The real database was backed up and restored, so the Gemini reports were kept.
- Open: O-12 (generating a report for an already-filed alert is allowed: a rule for the user to decide).
- The app is running again at http://127.0.0.1:5000.

## 2026-12-03: Step 11, Phase 4 Testing - Cycle 5 (backup model, internet drops)
- Real B-1…B-3 runs through the web app failed on Google's side: every "flash" model gave 503; only `gemini-3.5-flash-lite` answered.
- **F-16** (the user chose "Add backup model"):
  - New optional `.env` setting `GEMINI_FALLBACK_MODEL=gemini-3.5-flash-lite`, used once if the main model is still busy or too slow.
  - Each attempt records the model that really answered.
- **F-17:** a short internet drop is now retried.
- Real runs: the backup answered and the checks fixed its mistakes. Later attempts were then stopped by an internet drop and the free daily quota, so B-1…B-3 are still not completed.
- Regression run: **pytest 316/316**, C-11 8/8, flow & security 19/19, compliance check 108/108.
- `.env.example`: example model is now `gemini-3.5-flash`, plus the backup line (key line still empty).
- The app is running at http://127.0.0.1:5000.

## 2026-12-07: Step 11, Phase 4 Testing - Cycle 6 (clearer errors, tidy alert list, offline demo)
- Why reports showed "error": none failed a check. 2 were stopped mid-way; 15 got no usable Gemini answer (timeout, 503, 429 quota, internet drop).
- **F-18:** when the free *daily* quota is used up, the app no longer retries. It says when the quota resets (about 1:30 PM India time) and goes straight to the backup model.
- **F-19:** the alert list shows working reports first and folds failed tries under "N failed tries". The review page of a failed try names the model problem.
- Clean-up (the user agreed): the 17 old error reports were deleted after a backup (`data/backups/fraud_poc_before_cleanup_2026-12-07.db`); the audit log records it.
- Real Gemini for A-1004/A-1005 failed again: 503 on both models (Google overloaded). The other runs were stopped.
- **Offline demo mode** (the user agreed): RPT-0031…RPT-0035 made for A-1004…A-1008, 5/5 passed and matched the expected facts. They are labelled "fake-model (offline demo, not AI)". B-1…B-3 with a real model are still open.
- Regression run: **pytest 321/321**. C-11, flow & security and the compliance check were not re-run (see 04-testing 2.6d).
- The app is running in offline demo mode at http://127.0.0.1:5000.
- **Next (user):** turn on billing in Google AI Studio, then switch back to Gemini and run B-1…B-3.

## 2026-12-08: Step 8A (Development) - case page, safer Generate, search, role links, "filed" rule
- **Check against the design first** (no changes): most of the review screen was already there.
  - Partly there: APPROVED banner (footer only), Back to Alerts (top bar only), feedback summary (Metrics page only).
  - Missing: loop attempts panel, audit log page.
- **Built (after the user's OK):**
  1. Clicking an alert ID opens a read-only **case page** (alert, customer, KYC/AML, flagged transactions, timeline), from `collect_case()` for that alert only.
  2. **Generate:** the button disables at once and shows "Generating... (up to 3 tries)". The **server** refuses a second run for the same alert (409). A failed run shows a clear message and keeps **no empty report**; its attempts stay in `loop_runs`, `runs/` and the audit log.
  3. **"A draft already exists for this alert. Generate a new one?"** with Cancel / Generate.
  4. **Search** (alert ID or name) and **filters** (status, fraud type) on the Alerts page, through the address bar.
  5. **Role links:** Metrics for the compliance head and admin, and a new **Audit log** page for admin only. The server refuses other roles (403).
  6. **Data fix (the user agreed):** A-0901 and A-0902 changed from `filed` to **`closed`** (earlier alerts closed before this app). The database was backed up first. A **database trigger** now refuses `filed` without an approved report.
- Tests: 21 new (`tests/test_step8a.py`), 2 updated to the "no empty report" rule. **342 passed.** The running app was also checked on the real data.
- Not built (not in this step): loop attempts panel, APPROVED banner at the top, review-page Back link, feedback page.
- The app is running in offline demo mode at http://127.0.0.1:5000.

## 2026-12-11: Step 8B (Development) - reports only for open alerts (O-12)
- **Finding:** Rohan Mehta's RPT-0036 / RPT-0037 were "needs manual attention" with empty sections. They were made for **A-0901**, his old closed alert, which has no evidence in the app (0 transactions, KYC or logs). The checks rightly refused an empty report 3 times; nothing was invented.
- **Fix (the user agreed):** Generate now works only for **open** alerts. Closed and filed alerts show "No new reports" and "Reports are made only for open alerts." The server also refuses (409) and logs it in the audit log.
- RPT-0036 / RPT-0037 were kept (not deleted).
- Tests: 3 new in `tests/test_step8a.py`. **345 passed.** Checked in the running app: A-0901 / A-0902 have no button; A-1001…A-1008 still do.
- The app is running in offline demo mode at http://127.0.0.1:5000.

## 2026-12-15: Step 8C (Development) - show the analyst why a report failed or was rejected
- **Finding:** the reasons were saved but hard to see. A rejection's reason was only in a small table at the bottom of the review page. Failed checks showed code names only. The Alerts page showed just a status word.
- **Fix (the user agreed):**
  - Review page: a red box "REJECTED by <analyst> on <time>", with the category and the reason.
  - Review page: plain words for every failed check (new file `checks/check_explanations.py`), with the code name and exact error still shown.
  - Alerts page: one short reason line under rejected, needs-manual-attention and not-generated reports.
- No change to the checks, the AI, the database tables or the roles.
- Tests: 7 new (`tests/test_step8c.py`), including a `<script>` reason shown safely as text. **352 passed.**

## 2026-12-16: README rewritten for GitHub (documentation only)
- `README.md` rewritten so a GitHub reader can see what was built: summary, the 3 loops, the step-by-step flow with files, tech stack, security features, steps done, results, how to run, folder map and docs guide.
- Only work that was actually done is included (no future plans). Every fact was checked against the code, `requirements.txt`, `.env.example` and this log.
- No app code changed. `docs/03-development.md` was not changed (the user asked for that).
- Pre-push check: no API-key-shaped text found in the files meant for Git. `data/backups/` (2 database copies) is not in `.gitignore` yet.

## 2026-12-16: all docs brought up to date (documentation only)
- `docs/01-requirements.md`: FR-1/FR-9/FR-11/AC-9 evidence now includes Steps 8A–8C (database trigger, open-alerts-only, plain-words reasons); new "Update after Steps 8A–8C" note; test count 352. No status changed.
- `docs/02-design.md`: as-built design updated: flow, folder structure (new pages, `check_explanations.py`, `generate.js`, 17 test files), alert status `closed` + triggers, new audit actions, case page and audit log screens, new security rules, changes 29–36, glossary (trigger, backup model).
- `docs/03-development.md`: "Known limits" fixed (real Gemini *was* run: 10 passed, the rest limited by Google's free quota; exports were checked by eye), Step 9 test count note, "What comes next" updated.
- `docs/04-testing.md`: status banner updated, new section 2.8 (tests from Steps 8A–8C: 342 → 345 → 352), O-12 marked fixed, scripts still to re-run listed.
- `05-deployment.md` and `06-maintenance.md` unchanged ("Not started yet" is still true). No code changed, nothing pushed to GitHub.

## 2026-12-16: docs checked against the real project
- Checked every `.md` file against the project: all 89 file paths named in the docs exist; the full suite shows **352 passed**; the database has the 10 tables, 2 "filed" triggers, alert statuses `open`/`closed` and 3 demo users that the docs describe.
- `README.md`: the AI-model row now says most real test runs used `gemini-3.6-flash` (from `loop_runs`); the docs table lists 05 and 06.
- `docs/05-deployment.md` and `docs/06-maintenance.md`: still **not started**, but each heading now states the real situation (local only, nothing deployed) instead of a bare "Not started yet". Nothing new was claimed.
- No code changed, nothing pushed.

## 2026-12-16: `data/backups/` kept out of Git
- `.gitignore`: added `data/backups/` (2 old database copies with users and the audit log), so it won't be pushed to GitHub. The files stay on this PC.
- `README.md` and `docs/02-design.md` now list it as "not in Git".
