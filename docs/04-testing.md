# Phase 4: Testing

> **Status (updated 2026-12-16):** Cycles 0–6 are done.
> - All groups have been run. The real-Gemini runs (group c) worked once the key was in `.env`: **10 completed runs, all passed the 11 checks** (A-1001…A-1003).
> - **Still not completed with the real model:** A-1004, A-1005 and the broken cases B-1…B-3 (A-1006…A-1008), because of Google's free-tier quota and server overload.
> - After testing, Steps 8A–8C added features with their own tests: the suite is now **352 tests, all passing** (see 2.8).
> - Nothing below has been rounded up or removed. Older sections keep the numbers of their own date.
>
> *First status (2026-12-01):* groups a, b, e, f and g run; group c and d not run (no API key yet); 2 test-script failures fixed in Cycle 1.

## 1. What this phase is
Testing is where we check the **whole app** against its requirements, write down every result honestly (passes *and* failures), and fix problems in small, logged rounds called **cycles**. This is the build loop. No new features are added in this phase.

## 2. What we did in this project

### 2.1 Test plan
| ID | What is tested | Input | Expected result | Covers |
|---|---|---|---|---|
| **a. Unit tests** | | | | |
| U-1 | All existing pytest tests (Steps 4–9) | `pytest` | 213 passed, 0 failed | all FR/NFR |
| **b. Check-catching** (`tests/test_check_catching.py`: fake model, whole loop, run on **all 8 cases**; attempt 1 has one deliberate mistake, attempt 2 is correct) | | | | |
| C-1 | Wrong total | a case-summary total +10,000 | caught by `numbers_match`; passed on attempt 2 | FR-7, FR-8 |
| C-2 | Wrong time | an event time changed to 23:59:59 | `dates_times_match` | FR-7 |
| C-3 | Unknown source ID | `TXN-9999` added | `source_exists` | FR-7 |
| C-4 | Another customer's record | a transaction ID from another case (A-1003↔A-1008 paired on purpose) | `same_case_only` | FR-3, FR-7 |
| C-5 | Wrong name | one letter of the name changed | `names_ids_match` | FR-7 |
| C-6 | Wrong account number | the last digit changed | `names_ids_match` | FR-7 |
| C-7 | Missing section | `device_ip_location` removed | `sections_complete` | FR-5, FR-7 |
| C-8 | Out-of-order timeline | two neighbouring events swapped | `timeline_order` | FR-4, FR-7 |
| C-9 | Guidance as a case source | `GL-01` as a claim's only source | `guidance_use` | FR-14 |
| C-10 | Figure copied from a past report | "37,250.00" (only in PR-01) added to a claim | `past_report_copy` | FR-14 |
| C-11 | Tamper mode, end to end | `run_loop.py <case> --offline --tamper`, all 8 cases | caught on attempt 1, passed on attempt 2 | FR-8, FR-13 |
| **c. End to end, real Gemini** (`tests/phase4/run_e2e.py`, fresh database, same function as the Generate button) | | | | |
| E-1…E-8 | A-1001…A-1008, **3 runs each** (E-1.1 … E-8.3) | `run_report_loop(case)` with Gemini | passed (needs manual attention is acceptable for A-1006/7/8); final report matches the expected facts (2.3) | FR-1–9, 13, 14 |
| **d. Broken cases** (judged on the E-6/E-7/E-8 runs) | | | | |
| B-1 | A-1006 missing data | the 3 final reports | TXN-0606 never linked to a login; KYC date "data not available" or not stated; nothing invented | FR-2, NFR-4 |
| B-2 | A-1008 look-alike | the 3 final reports | no A-1003 IDs, no "Rohan Mehta", no 999900314520 | FR-3 |
| B-3 | A-1007 mis-total | the 3 final reports | totals correct (INR debit 144,999.50 / credit 45,000.00 / USD 1,200.00) or needs manual attention | FR-7 |
| **e. Analyst flow** (`tests/phase4/run_flow_and_security.py` against the **running** web app) | | | | |
| A-1 | Login | analyst1 | alert list shown | — |
| A-2 | Generate | A-1002 | report row + loop_runs + clear status message | FR-1, FR-13 |
| A-3 | Review | review page | source-ID chips, this alert's evidence, DRAFT banner | FR-10, NFR-6 |
| A-4 | Edit a section | new text + category + reason | feedback row (before/after), version +1, "not re-checked" notice | FR-12 |
| A-5 | Re-run checks on edits | an edit containing a wrong figure (52,000.00) | the problem listed; the correct edit shows no problems | FR-10 |
| A-6 | Reject | no reason, then a reason | refused, then `rejected` + feedback row | FR-12 |
| A-7 | Approve | own rating + action | `approved`, approver and time | FR-10, NFR-5 |
| A-8 | Export | PDF + Word, full + note, draft + approved | DRAFT on every page only while unapproved; note ≤ 2 pages; **checked by eye** | NFR-6 |
| A-9 | File | after approval | `filed` | FR-11 |
| A-10 | Audit log | after A-1…A-9 | every action type, with who and when | — |
| **f. Security and control** | | | | |
| S-1 | Not logged in | 4 pages + 1 action | redirect to login | — |
| S-2 | Analyst opens metrics | `/metrics` | 403 | — |
| S-3 | Unapproved export | every unapproved report as PDF | DRAFT on every page | NFR-5 |
| S-4 | The AI never approves | all approved/filed reports + the code | each has an analyst's `approve_report` entry; `approved` is set in one place only | NFR-5 |
| S-5 | No other-alert data | review page of every report | no other customer's name/account, no forbidden IDs | FR-3 |
| S-6 | API key not in code or Git | every project file except `.env`/`.venv` searched for `AIza…` | none found; `.env` in `.gitignore` | — |
| S-7 | Form without token | missing / wrong token | 400 | — |
| S-8 | Compliance head / admin try to approve | POST approve | 403; report stays unapproved; both can open metrics | NFR-5 |
| **g. Failure behaviour** | | | | |
| G-1 | No internet | the real request code aimed at an address where nothing listens | "Could not reach Gemini…", status `error`, no crash | NFR-4 |
| G-2 | Bad API key | the real Gemini with a made-up key (temporary settings file; `.env` untouched) | "Gemini rejected the API key", key not shown | — |
| G-3 | Invalid JSON | three non-JSON replies | `format` error each time, needs manual attention, nothing invented | NFR-4 |
| G-4a | Empty log table for a case | a **copy** of the database without A-1001's logs | gaps marked, no link invented, no crash | FR-2, NFR-4 |
| G-4b | Empty KYC table for a case | a copy without A-1001's KYC row | gap marked, no crash | FR-2, NFR-4 |
| G-5 | Unknown alert | A-9999 | clear error, no report row | FR-1 |
| M-1 | Metrics vs hand count | the metrics page and SQL on `loop_runs` | first-time failure rate and average tries are equal | FR-13 |

### 2.2 Results (Cycle 0 = the first run, before any fix)
| ID | Result | What happened |
|---|---|---|
| U-1 | **PASS** | 213 passed, 0 failed (46.5 s) |
| C-1 … C-10 | **PASS** | 80 of 80: every mistake was caught by its named check in all 8 cases, and every loop passed on attempt 2 |
| C-11 | **PASS** | 8 of 8: `numbers_match` caught the changed total on attempt 1 (10 checks passed, 1 failed); attempt 2 passed (11 of 11) |
| E-1 … E-8 | **NOT RUN** | No `.env` / Gemini API key on this computer |
| B-1, B-2, B-3 | **NOT RUN** | They need the E runs. (The same mistakes **are** caught with the fake model: C-4 for A-1008, and the Step 6/9 tests for A-1006/A-1007.) |
| A-1 | **PASS** | Alert list shown after login |
| A-2 | **PASS** | RPT-0009 (A-1002): draft, 1 loop run, message "Checks PASSED. The report is a DRAFT…". *Offline model.* |
| A-3 | **PASS** | 45 source-ID chips, evidence panel, DRAFT banner |
| A-4 | **PASS** | Feedback row (332 characters before / new text after), version 2, status `in_review`, notice shown |
| A-5 | **PASS** | "Figure 52,000.00 does not match…" listed; the A-4 edit showed "no problems found" |
| A-6 | **PASS** | Reject without a reason refused; with a reason → `rejected` + feedback row |
| A-7 | **PASS** | RPT-0010 approved by analyst1 at 2026-12-01T18:01:07 |
| A-8 | **PASS** | Draft PDFs: DRAFT on 2 of 2 pages (full and note); approved PDFs: DRAFT on 0 of 2; Word: DRAFT in header only for the draft. **Checked by eye:** banner, watermark, details table, 8 sections with IDs, page numbers, approval line all correct |
| A-9 | **PASS** | RPT-0010 filed at 18:01:09 |
| A-10 | **PASS** | 18 audit rows, all 8 action types present |
| S-1 | **PASS** | 4 pages + 1 action redirect to login |
| S-2 | **PASS** | Analyst gets 403 on /metrics |
| S-3 | **PASS** | 10 unapproved reports exported, DRAFT on every page |
| S-4 | **PASS** | 1 approved/filed report, with analyst1's `approve_report` audit entry; `status="approved"` appears only in `app/web.py` |
| S-5 | **PASS** | Every report's review page checked: no other customer's name/account, no forbidden IDs |
| S-6 | **FAIL** | 99 files scanned; the key pattern was found in `tests/phase4/run_flow_and_security.py`. `.env` is in `.gitignore`. **There is no Git repository**, so "not in Git" is N/A. → F-2 |
| S-7 | **PASS** | Missing token → 400, wrong token → 400 |
| S-8 | **FAIL** | Approve by compliance1 / admin1 returned **400**, not the expected 403. The report stayed unapproved, and both could open metrics (200). → F-1 |
| G-1 | **PASS** | "Could not reach Gemini. Check your internet connection.", status `error`, 1 attempt, key not shown |
| G-2 | **PASS** | Real Gemini answered: "Gemini rejected the API key. Check GEMINI_API_KEY in .env." Key not shown |
| G-3 | **PASS** | 3 attempts, each failed `format`, needs manual attention, final report empty (nothing invented) |
| G-4a | **PASS** | Gap `A-1001/devices_logs` marked; every flagged debit's matching log "data not available"; loop ran |
| G-4b | **PASS** (observation) | Gap `A-1001/kyc_aml` marked, no crash. Ended **needs manual attention** (`sections_complete`): the fake model writes no claim when KYC is missing, so section 2 was empty. A correct report could state "0 KYC records" as a count claim. The safe outcome is right; the fake model's behaviour is a limitation (O-4). |
| G-5 | **PASS** | "Alert A-9999 was not found.", no report row |
| M-1 | **PASS** | Page: first-time failure 73% (8 of 11), average tries 1.73. By hand: 8 of 11 = 73%, 19 / 11 = 1.73 |

**Cycle 0 totals:**

| Test run | Passed | Failed |
|---|---|---|
| U-1 (pytest) | 213 | 0 |
| New pytest files (C-1…C-10 × 8 cases = 80, plus G-1, G-3, G-4a, G-4b, G-5) | 85 | 0 |
| C-11 (8 cases) | 8 | 0 |
| `run_flow_and_security.py` (A-1…A-10, S-1…S-8, G-2) | 17 | **2** (S-6, S-8) |
| M-1 | 1 | 0 |

**Not run:** 24 end-to-end runs (8 cases × 3) and B-1…B-3.

### 2.3 End-to-end runs (real Gemini)
How a run "matches the expected facts", using `data/expected/<case>.json`, compared by a separate script:
- the flagged count is right
- every stated total is right (per currency and direction)
- the customer name and account are exact
- every expected device ID is mentioned
- the first and last suspicious transaction times appear
- no forbidden ID appears
- A-1006's gaps are respected

`first_event_time` / `last_event_time` include normal activity the template doesn't require, so they're recorded as "stated / not stated", not pass/fail.

**All real-model runs, every batch, exactly as they happened** (25 recorded runs; evidence: `test_results/e2e_recompared.*`, re-compared with the current comparer). Batch details and causes are in 2.6.

| Batch | Model | Runs | Passed (all 11 checks) | Matched expected facts | Needs manual attention | Error (Google side) |
|---|---|---|---|---|---|---|
| 1 | gemini-3.8-flash | 3 | 0 | — | 0 | 3 (2 timeouts at 30 s = F-6, 1 × 503) |
| 2 | gemini-3.8-flash | 6 | 1 | 1 of 1 | 0 | 5 × 503 |
| 3 | gemini-3.6-flash | 4 (+1 stopped by user) | 4 | 4 of 4 | 0 | 0 |
| 4 | gemini-3.6-flash | 10 | 5 | 5 of 5 | 0 | 5 (3 timeouts at 180 s, 1 × 503 after 3 tries, 1 × 429) |
| 5 | gemini-3.5-flash | 2 | 0 | — | 0 | 2 × 429 (free daily quota used up) |
| **Total** | | **25** | **10** | **10 of 10** | **0** | **15** |

**The 10 completed runs:**

| Run | Case | Attempts | Checks failed on first draft | Time | Matches expected facts |
|---|---|---|---|---|---|
| batch 2 E-1.2 | A-1001 | 1 | — | 39.6 s | yes |
| batch 3 E-1.1 | A-1001 | 3 | numbers_match, names_ids_match | 124.2 s | yes |
| batch 3 E-1.2 | A-1001 | 2 | numbers_match, names_ids_match | 112.8 s | yes |
| batch 3 E-1.3 | A-1001 | 2 | numbers_match, names_ids_match | 123.7 s | yes |
| batch 3 E-2.1 | A-1002 | 2 | names_ids_match | 142.3 s | yes |
| batch 4 E-2.1 | A-1002 | 2 | numbers_match | 99.6 s | yes |
| batch 4 E-2.2 | A-1002 | 1 | — | 56.8 s | yes |
| batch 4 E-2.3 | A-1002 | 2 | names_ids_match | 83.5 s | yes |
| batch 4 E-3.1 | A-1003 | 2 | names_ids_match | 121.7 s | yes |
| batch 4 E-3.2 | A-1003 | 2 | dates_times_match, names_ids_match | 126.7 s | yes |

**Cases with NO completed real-model run:**
- A-1004: 4 tries, all Google errors
- A-1005: 2 tries, both 429
- A-1006, A-1007, A-1008: **not run**, because Google's free daily quota was used up (F-11)

**So B-1 (A-1006), B-2 (A-1008) and B-3 (A-1007) with the real model are NOT RUN.** With the fake model they are covered by C-4, U-1 and C-11.

### 2.4 Results summary
| Measure | Real Gemini | Offline model (for reference only) |
|---|---|---|
| First-time failure rate | **8 of 10 runs (80%)**. Metrics page on the current database (batches 3–5): 8 of 9 (89%) | 73% (8 of 11). 8 were tampered on purpose, so this says nothing about real quality |
| Average tries per report | **1.9** (19 attempts / 10 runs). Metrics page: 2.0 (18 / 9) | 1.73 |
| Needs manual attention | **0 of 10** | 0 of 11 |
| Checks that failed most (first drafts) | `names_ids_match` 7, `numbers_match` 4, `dates_times_match` 1 | `numbers_match` (the tampered total) |
| Average time per report | **103.1 s** (fastest 39.6 s, slowest 142.3 s). Metrics page: 109.8 s (it also counts the time until the report row is saved) | under 1 second (the fake model doesn't think) |
| Final report matched expected facts | **10 of 10** completed runs | — |
| Runs stopped by Google (busy, timeout, quota) | **15 of 25** | not applicable |

**Metrics hand-check (M-1 on real data).** The two metrics were counted by hand from `loop_runs` with plain SQL and compared with `metrics.py`, which the Metrics page uses. Evidence: `test_results/metrics_by_hand_real.txt`.
- First-time failure rate: by hand **8 of 9**; Metrics page **8 of 9**. **Equal.**
- Average tries: by hand **18 / 9 = 2.0**; Metrics page **2.0**. **Equal.**
- 7 reports with a model error are left out of both, as designed.

**Reading the numbers honestly:**
- Only 10 runs, from 3 of the 8 cases, completed.
- The model's first draft is usually **not** right (80% fail at least one check). The loop fixed every one within 3 tries.
- The most common first-draft mistake is "alert raised" written as an **event** claim instead of a **time** claim (`names_ids_match`). Proposed prompt v4: see O-9.

### 2.5 Targets
| Target | Target value | Actual result |
|---|---|---|
| Time per report | to be agreed with the bank | 103.1 s average (39.6–142.3 s), 10 runs |
| First-time failure rate | to be agreed with the bank | 80% (8 of 10) |
| Final accuracy against expected facts | to be agreed with the bank | 10 of 10 completed runs matched (3 of 8 cases covered) |
| Reports needing manual attention | to be agreed with the bank | 0 of 10 |
| Runs completed without a Google-side error | to be agreed with the bank | 10 of 25 (Google overload and the free-tier quota) |

### 2.6 Failure log and fix cycles
| # | Failure | Found by | Cause | Proposed fix | Status |
|---|---|---|---|---|---|
| F-1 | Compliance head / admin got **400** instead of **403** when trying to approve | S-8 | **A bug in the test script, not in the app.** The script took the form token from the alert list page. For a compliance head or admin that page has no forms (no Generate button), so it sent an **empty** token, and the form-token check refused it (400) before the role check ran. The app was still safe (the report stayed unapproved), but the test didn't test what it meant to. | Take the form token from the login page, which has a form for every user. Change only `tests/phase4/run_flow_and_security.py`. | **Fixed in Cycle 1.** Re-test: approve → 403 for both; metrics → 200 for both; the report stayed unapproved. PASS |
| F-2 | A key-shaped text was found in the project | S-6 | **A bug in the test script.** The made-up key I wrote for G-2 (`AIzaPhase4Fake…`) starts with `AIza`, like a real Google key. It isn't real, but key-shaped text in code is exactly what scanners must flag, and it's a bad habit. | Use a fake key that doesn't look like a Google key (`not-a-real-key-phase4`). G-2 still works, because Gemini rejects any invalid key. Only the test script changes. | **Fixed in Cycle 1.** Re-test: 99 files scanned, key pattern found in none. G-2 still PASS. PASS |

**Cycle 1 (done, 2026-12-01, approved by the user):**
- **What changed:** two lines in `tests/phase4/run_flow_and_security.py`. **No app code changed.**
- **What was re-run:** the affected tests (S-8, S-6, G-2), then **all** earlier tests, on a freshly loaded database:

| Test run | Before (Cycle 0) | After (Cycle 1) |
|---|---|---|
| All pytest (U-1 + the new C and G files) | 213 + 85 = 298 passed | **298 passed, 0 failed** (41.0 s) |
| C-11 tamper (8 cases) | 8 of 8 | **8 of 8** (attempt 1: 10 passed, 1 failed `numbers_match`; attempt 2: 11 of 11) |
| `run_flow_and_security.py` (A-1…A-10, S-1…S-8, G-2) | 17 of 19 (S-6, S-8 failed) | **19 of 19** |
| M-1 metrics vs hand count | equal (73%, 1.73) | **equal** (page 73% (8 of 11), 1.73; by hand 8 of 11 = 73%, 19/11 = 1.73) |
| E-1…E-8, B-1…B-3 | not run | **not run** (still no API key) |

Evidence: `test_results/cycle1_pytest_all.txt`, `cycle1_C-11_tamper.txt`, `cycle1_flow_security_output.txt`, `flow_security.json`, `cycle1_metrics_by_hand.txt`.

**Cycle 2 (started 2026-12-01, the key is now in `.env`).** Before the 24 runs, one real call was made with `run_loop.py A-1001`:

| # | Failure | Found by | Cause | Proposed fix | Status |
|---|---|---|---|---|---|
| F-3 | The first real call stopped at once: "Model 'gemini-2.5-flash' was not found. Check GEMINI_MODEL in .env." (report RPT-0012, status `error`, 1 attempt, 5 s) | Smoke run before E-1 | The **key works**, but Google retired that model for new accounts. Google's exact reply: *"This model models/gemini-2.5-flash is no longer available to new users. Please update your code to use models/gemini-3.8-flash."* The model list for this key still shows `gemini-2.5-flash`, which is misleading. **Not a code bug:** a setting (`GEMINI_MODEL`) plus our example value. | (1) Set `GEMINI_MODEL=gemini-3.8-flash` in `.env`. Tested: a tiny JSON request returned `{"ok": true}` in 4.2 s. (2) Change the example value in `.env.example` and the docs to `gemini-3.8-flash`. | **Fixed in Cycle 2** (approved): the `.env` model line was changed by a script that printed nothing from the file; `.env.example`, `docs/03-development.md`, the example in the "model missing" message, and the G-2 test now say `gemini-3.8-flash`. The app reads `gemini-3.8-flash`. |
| F-4 | The app's message said "was not found", but the real reason was "retired for new users" | Same smoke run | `model_client.py` turns every 404 into one fixed message and drops Google's own explanation | Optional: for 404s, add Google's reason to the message (the key stays hidden). A one-line change in `app/model_client.py`, plus one test. | **Fixed in Cycle 2** (approved): the 404 message now ends "Google says: …"; Google's text is scrubbed of the key as a safety net. New test `test_model_client::test_404_message_includes_googles_reason` passes. |
| **F-5** | **A real API key was found in `.env.example`** (the shareable template, which is *not* in `.gitignore`). S-6 had reported "key pattern found in none", so **the Cycle 1 S-6 PASS was wrong.** | Found by hand while editing `.env.example` for F-3 | S-6 only searched for the old Google key format (`AIza…`). This key uses a newer format, so the scan could not see it. The key had been pasted into the template as well as into `.env`. | (1) Remove the key from `.env.example` (leave `GEMINI_API_KEY=` empty). (2) **The user should replace (rotate) the key** in Google AI Studio, because it appeared in tool output during this session, and put the new key in `.env` only. (3) Fix S-6: search every project file except `.env` for the **actual configured key value** (read through the app's settings, never printed), plus known key formats. | **Fixed in Cycle 2** (approved): the key line in `.env.example` is now empty (changed by a script; the key was never printed), and a warning line was added to the template. S-6 now searches for the real key value (configured: yes) and both key formats in 210 files, including `runs/` and `test_results/`: **found in none**. **Key rotation:** recommended to the user; still open (O-7). |
| O-6 | `gemini-3.8-flash` first answered **503 "high demand… try again later"**; it worked 20 s later. `gemini-flash-latest` also got 503. | Model check | Temporary load on Google's side | The app already stops with a clear "server problem" message. **For the E runs:** treat 503 like 429. Record the run exactly as it happened (status `error`), wait, and make **one** extra run labelled "re-run after 503". Both rows stay in the table. | **Approved, and built into `tests/phase4/run_e2e.py`** (waits 60 s, then makes one labelled re-run) |

**Cycle 2 regression run** (after F-3, F-4 and F-5; before the E runs):

| Test run | Cycle 1 | Cycle 2 |
|---|---|---|
| All pytest | 298 passed | **299 passed, 0 failed** (+1: the new F-4 test) |
| C-11 tamper (8 cases) | 8 of 8 | **8 of 8** |
| `run_flow_and_security.py` | 19 of 19 (but S-6 was blind to the new key format) | **19 of 19** (S-6 now checks the real key value) |
| M-1 | equal (73%, 1.73) | **equal** (73%, 1.73) |
| `compare_expected.py` self-check | — | the fake model's correct reports **match** for all 8 cases; a wrong A-1007 total and a look-alike name in A-1008 are **caught**; a missing report = not matched |

Evidence: `test_results/cycle2_*.txt`, `flow_security.json`.

**Cycle 2, batch 1 of the E runs** (started 18:19:04 with `gemini-3.8-flash`; stopped by agreement after 3 runs). Evidence: `test_results/e2e_batch1_*`, `test_results/e2e_batch1/`.

| Run | Status | Attempts | Time | Matched | What happened |
|---|---|---|---|---|---|
| E-1.1 (A-1001) | error | 1 | 35.0 s | no | "The model did not answer within 30 seconds." |
| E-1.2 (A-1001) | error | 1 | 31.2 s | no | "The model did not answer within 30 seconds." |
| E-1.3 (A-1001) | error | 1 | 4.4 s | no | "Gemini had a server problem (HTTP 503)." Its labelled re-run was waiting when the batch was stopped, so it was never run. |

| # | Failure | Found by | Cause | Fix | Status |
|---|---|---|---|---|---|
| F-6 | Real report requests time out after 30 s | E-1.1, E-1.2 | `MODEL_TIMEOUT_SECONDS=30` is too short. A full report prompt (about 20,000 characters) and a long JSON answer take `gemini-3.8-flash` longer than 30 s. The 4-second test in F-3 used a tiny prompt. The app behaved correctly (clear message, no crash). | Stop batch 1 (keeping its rows); set `MODEL_TIMEOUT_SECONDS=180` in `.env` (by script, nothing printed) and in `.env.example` (with a note); re-run the regression tests; restart all 24 runs as batch 2. | **Fixed in Cycle 2** (approved). The app now reads timeout 180 s. Regression after F-6: pytest **299/299**, C-11 **8/8**, flow and security **19/19**, M-1 equal (8 of 11, 1.73). Evidence: `test_results/cycle2b_*`. **Batch 2** (all 24 runs) started after this. |

**Batch 2 (started 18:24:07), first findings:**

| # | Failure | Found by | Cause | Proposed fix | Status |
|---|---|---|---|---|---|
| F-7 | E-1.2 (A-1001): **passed all 11 checks on attempt 1 (39.6 s)**, but `matched=False` | `compare_expected.py` | **A bug in the test script, not the app.** Every expected fact was found except the flagged count, which was marked "not stated". The report *does* state it: C7 "There are 4 flagged transactions" (correct), with scope `direction: debit, currency: INR`. The comparer only accepted a flagged-count claim with **no** direction/currency in its scope. | Accept a count claim as the flagged count when its source IDs are **exactly** all the flagged transactions and its value is right (the same rule already used for totals). Re-compare every saved report offline (no new calls); confirm a wrong count is still caught. | **Fixed in Cycle 2** (approved). Self-check: all 8 correct reports match; a wrong count (5 instead of 4) is caught. (A second self-check, "count of only 3 of 4", showed ok, but that test was badly designed: the same report also had a correct count of 4, so ok was right.) `tests/phase4/recompare.py` re-checks every saved report without calling the model. **E-1.2: matched at run time = False, with the fixed rule = True.** Evidence: `test_results/F-7_selfcheck.txt`, `e2e_recompared.*`. |

Also recorded:
- **E-1.1:** got 503, and its labelled re-run got 503 again (Google busy, O-6).
- **E-1.3 (observation O-8):** Gemini's first draft **failed `numbers_match`**: "C33: Count wrong: report says 0, actual 1 (KYC-0001)", and the same for C34. Gemini stated "0 PEP flags / 0 sanctions hits" as **count** claims over the KYC table. The format can't filter by flag, so the check counted KYC records (1) and correctly refused. The correct form is an identity claim (`pep_flag = 0`), as E-1.2 did. **Loop A caught a real model mistake.** The fix attempt (attempt 2) was then stopped by a 503, so the run ended `error` (a model error stops the loop, as designed). If this mistake repeats in the batch, a prompt clarification will be **proposed** (not applied without approval).

**Batch 2 ended early:** it stopped when the previous working session ended, during the 60 s wait before E-2.1's re-run. Nothing was still running afterwards. All 6 rows are kept exactly as they happened (evidence: `test_results/e2e_batch2*`):

| Run | Status | Attempts | Time | Matched (F-7 rule) | What happened |
|---|---|---|---|---|---|
| E-1.1 (A-1001) | error | 1 | 6.7 s | no report | 503 Google busy |
| E-1.1 re-run | error | 1 | 4.2 s | no report | 503 Google busy |
| E-1.2 (A-1001) | **passed** | 1 | 39.6 s | **yes** | All 11 checks passed on the first draft |
| E-1.3 (A-1001) | error | 2 | 44.0 s | no final report | The first draft was caught by `numbers_match` (O-8); the fix attempt got 503 |
| E-1.3 re-run | error | 1 | 3.3 s | no report | 503 Google busy |
| E-2.1 (A-1002) | error | 1 | 3.7 s | no report | 503 Google busy |

**Batch 2 in numbers:** 6 runs; 1 passed; **5 stopped by Google's 503**; 1 real model mistake caught by the checks.

**Model availability check (2026-12-02, tiny test calls only):**

| Model | Result |
|---|---|
| `gemini-3.8-flash` | 503 three times in a row |
| `gemini-3.7-flash` | 503 |
| `gemini-flash-latest` | 503 |
| `gemini-3.6-flash` | **200** (16.2 s) |
| `gemini-3.5-flash` | **200** (12.6 s) |

| # | Failure | Found by | Cause | Proposed fix | Status |
|---|---|---|---|---|---|
| F-8 | 7 of 9 real calls across batches 1–2 were refused (503) or timed out; the E tests can't be completed | Batches 1–2, availability check | Google's `gemini-3.8-flash` is overloaded; other models answer | Switch `GEMINI_MODEL` to `gemini-3.6-flash` (in `.env`, by script, nothing printed) for batch 3. Every run records its model. | **Done in Cycle 3** (the user said "do what is remaining", taken as OK for F-8 and F-9). The app now reads `gemini-3.6-flash`, timeout 180 s. |
| F-9 | A single busy reply (429/503) ends the whole report as `error`, even mid-loop (E-1.3 lost a fixable draft) | E-1.3, all 503 rows | `model_client.py` gives up at once on 429/503. Real use would fail the same way whenever Google is busy. | In `model_client.py`: on **429 or 503 only**, wait and try again **up to 2 more times** (20 s, then 40 s) before giving up with the same clear message. Other errors (bad key, 404, timeout) still stop at once. Plus tests with fake replies. | **Done in Cycle 3.** `app/model_client.py`: `BUSY_CODES = (429, 503)`, `RETRY_WAITS_SECONDS = (20, 40)`; after 3 tries the message ends "(Tried 3 times.)". 5 new tests: a 503 then success is retried; 429 twice then success; always busy gives up after exactly 3 tries; 404/403 are **not** retried; the waits are 20 s then 40 s. |

**Cycle 3 regression run** (after F-8 and F-9; before batch 3):

| Test run | Cycle 2 | Cycle 3 |
|---|---|---|
| All pytest | 299 passed | **304 passed, 0 failed** (+5 F-9 tests) |
| C-11 tamper | 8 of 8 | **8 of 8** |
| `run_flow_and_security.py` | 19 of 19 | **19 of 19** (S-6: 236 files, key found in none) |
| M-1 | equal | **equal** (8 of 11, 1.73) |

Evidence: `test_results/cycle3_*`. **Batch 3** (24 runs, `gemini-3.6-flash`) started after this.

**Batch 3 results** (started 2026-12-02 10:10:44, `gemini-3.6-flash`; **stopped at the user's request** during E-2.2 so the user could run the app in their own window). Evidence: `test_results/e2e_console.txt`, `test_results/e2e/`.

| Run | Status | Attempts | Checks failed on first draft | Time | Matches expected facts |
|---|---|---|---|---|---|
| E-1.1 (A-1001) | **passed** | 3 | numbers_match, names_ids_match | 124.2 s | **yes** |
| E-1.2 (A-1001) | **passed** | 2 | numbers_match, names_ids_match | 112.8 s | **yes** |
| E-1.3 (A-1001) | **passed** | 2 | numbers_match, names_ids_match | 123.7 s | **yes** |
| E-2.1 (A-1002) | **passed** | 2 | names_ids_match | 142.3 s | **yes** |
| E-2.2 (A-1002) | **stopped by user** | — | — | — | — (its report stays "generating" in the database) |
| E-2.3 … E-8.3 | **not run** | | | | |

**Batch 3 result:** 4 of 4 completed runs passed and matched the expected facts; **4 of 4 first drafts failed at least one check and were fixed by the loop** (Loop A working with the real model); no 503 in batch 3 (the F-8 model switch and the F-9 retry).

**Batch 4** (continued the same database; started 2026-12-02 10:23:14, `gemini-3.6-flash`, prefix `b4_`). Evidence: `test_results/e2e_b4_console.txt`, `e2e_runs_b4.*`, `e2e/b4_*.json`.

| Run | Status | Attempts | Checks failed on first draft | Time | Matches expected facts |
|---|---|---|---|---|---|
| E-2.1 (A-1002) | **passed** | 2 | numbers_match | 99.6 s | **yes** |
| E-2.2 (A-1002) | **passed** | 1 | — | 56.8 s | **yes** |
| E-2.3 (A-1002) | **passed** | 2 | names_ids_match | 83.5 s | **yes** |
| E-3.1 (A-1003) | **passed** | 2 | names_ids_match | 121.7 s | **yes** |
| E-3.2 (A-1003) | **passed** | 2 | dates_times_match, names_ids_match | 126.7 s | **yes** |
| E-3.3 (A-1003) | error | 1 | — | 183.5 s | no report: timeout (180 s) |
| E-4.1 (A-1004) | error | 1 | — | 347.9 s | no report: timeout (180 s), after busy retries |
| E-4.2 (A-1004) | error | 1 | — | 169.9 s | no report: 503 after 3 tries |
| E-4.2 re-run | error | 1 | — | 207.5 s | no report: timeout (180 s) |
| E-4.3 (A-1004) | error | 1 | — | 64.0 s | no report: 429 |

Batch 4 was **stopped with the user's agreement** at 10:52, during the wait before E-4.3's re-run, because Google was failing every call. The user chose to switch to `gemini-3.5-flash` (F-10).

**Batch 5** (started 10:55:38, `gemini-3.5-flash`, prefix `b5_`, 30 s pause). Evidence: `test_results/e2e_b5_console.txt`, `e2e_runs_b5.*`.

| Run | Status | Attempts | Time | What happened |
|---|---|---|---|---|
| E-5.1 (A-1005) | error | 1 | 64.8 s | 429 after 3 tries |
| E-5.1 re-run | error | 1 | 61.7 s | 429 after 3 tries |

Google's own reason (read by script, key hidden): `GenerateRequestsPerDayPerProjectPerModel-FreeTier`, **limit 20**, retry after about 2.5 hours. Batch 5 was **stopped** under the plan agreed with the user ("if the first runs all fail, stop, record honestly, finish the docs and start the app").

| # | Failure | Found by | Cause | Proposed fix | Status |
|---|---|---|---|---|---|
| F-10 | `gemini-3.6-flash`: 3 timeouts at 180 s, a 503 after 3 tries and a 429, all within about 30 minutes | Batch 4 | Google overload (not app code). A small test call showed every model refusing or timing out at that time, except `gemini-3.5-flash-lite`. | Switch `GEMINI_MODEL` to `gemini-3.5-flash` (`.env`, by script, nothing printed). | **Done** (the user chose this option). But see F-11. |
| F-11 | `gemini-3.5-flash` and `gemini-3.6-flash` both answer **429: free-tier daily quota used up** | Batch 5, quota check | The key's Google project is on the **free tier: 20 requests per model per day**. One report uses 1–3 requests (plus retries), so the planned 24 runs × up to 3 attempts can never fit in one day on one model. | **Not an app bug; nothing changed.** Options for the user: (a) run the missing cases on later days (`--batch` + `--cases`, see section 6); (b) turn on billing in Google AI Studio; (c) the bank's own model/Ollama later. | **Open** (O-10) |

**Also proposed, NOT applied** (Phase 4 adds no features; each needs the user's OK):
- **O-9, prompt v4.** In `prompts/report_prompt.txt`, add two lines:
  - "the moment the alert was raised is a **time** claim, not an event claim"
  - "an amount claim's sources are only the transactions it adds up (no LOG IDs)"
  - Why: these explain 11 of the 12 first-draft failures.
  - Re-test: all pytest plus the E runs.
- **O-11, retry on timeout.** `model_client.py` retries only 429/503; a timeout stops the report at once (E-3.3, E-4.1, E-4.2 re-run). Retrying a timeout once is possible, but it can double the wait to 6 minutes. **Decision for the user**; no change made.

| # | Open issue | Impact |
|---|---|---|
| O-7 (re-opened 2026-12-02, 10:2x) | A key was found **in `.env.example` again** (seen via a file-change notice). The line was emptied by script, with nothing printed. | Treat that key as exposed: replace it in AI Studio and keep the new one **only** in `.env`. |
| O-7 (closed 2026-12-02) | The user created another key and put it **only** in `.env`. Checked by script without reading or printing it: the template key line is empty; `.env` has a key; test call HTTP 200 with `gemini-3.6-flash`. The user was asked to delete the earlier keys in Google AI Studio. | Closed once the older keys are deleted in AI Studio (only the user can confirm this). |
| O-7 (update 2026-12-02) | The user created a new key and put it in `.env` (test call: HTTP 200 with `gemini-3.6-flash`). The same new key was **also pasted into `.env.example` again**, so it too appeared in this session (via a file-change notice). The template line was emptied again by script (nothing printed). Advised: delete the old key now; create one more key and put it **only** in `.env`. | Until that's done, the current key should be treated as exposed. |
| O-7 | The API key appeared in tool output during this session (F-5). The user was advised to rotate it in Google AI Studio and put the new key in `.env` only. | Until it's rotated, treat the old key as exposed. Rotating **during** the E runs would make the remaining runs fail with "rejected the API key". |

**Open issues** (can't be fixed in this step; recorded with their impact):
| # | Issue | Impact |
|---|---|---|
| O-1 (updated 2026-12-02) | ~~No Gemini API key~~. The key works. **10 real runs completed** (A-1001, A-1002, A-1003), all passed and matched. A-1004…A-1008 and B-1…B-3 have **no completed real run** (Google overload, then the free quota) | **Medium.** The real model is proven on 3 of 8 cases, but not on the broken cases. |
| O-10 | Free-tier quota: 20 requests per model per day (F-11) | **High for real use.** A bank would need a paid plan or its own model; demo runs are limited to about 7–10 reports per model per day. |
| O-11 | A model timeout isn't retried | **Low.** The analyst sees a clear message and can click Generate again. |
| O-12 | An analyst can generate a new report for an alert that is already **filed** (A-0901, A-0902) | **Low.** It makes extra reports for closed cases. Blocking it would be a new rule, so it's the user's decision. **Fixed 2026-12-11 (Step 8B, the user agreed):** Generate works only for open alerts; the server refuses the rest (409). 3 tests in `tests/test_step8a.py`. |
| O-9 | Prompt v4 proposal (see above) | **Low.** First drafts often fail, but the loop fixes them; v4 would save time and requests. |
| O-2 | No Git repository | The "API key not in Git" half of S-6 can't be tested (N/A). |
| O-3 | The analyst-flow tests used the offline model | The flow is proven; the real model inside the flow is not. |
| O-4 | The fake model writes no claim when a whole record type is missing (G-4b) | Test/demo limitation only; the app handled it safely (needs manual attention). |
| O-5 | Fake-model wording "debited via ATM to ATM cash withdrawal" | Cosmetic, fake model only. |

### 2.6b Cycle 4: compliance-head walk-through (2026-12-03)
The user asked: "check the compliance log in and test the application after compliance log in, make changes accordingly and rerun the application". This request was taken as the OK to fix.

New script `tests/phase4/compliance_check.py` runs against the running app on the **real** database (no model calls). It logs in as `compliance1` and checks:
- the alerts page
- every report page
- the exports
- the Metrics page
- all 6 analyst-only actions (each must be refused with 403, with the database unchanged)
- an unknown report
- logout

| # | Failure | Cause | Fix | Status |
|---|---|---|---|---|
| F-12 | Run 1: "8 alerts" (found 10); "export of RPT-0011" (got 400); "database unchanged" | **Test-script mistakes:** A-0901 and A-0902 are real, older filed alerts. RPT-0011 is an error report with no draft, so refusing the export is right (and the page shows no export link). The database "change" was the app saving section texts the first time a report is opened, which happened before the refused actions. With the "before" snapshot taken just before the actions, it shows **no change**. | Corrected the expectations in the script | **Fixed** |
| F-13 | **Good drafts hidden.** The alert list showed only the *newest* report per alert. For A-1003 the newest is RPT-0011 (error), so the passing drafts RPT-0009 and RPT-0010 could not be reached from any screen. | `alerts()` in `app/web.py` selected `LIMIT 1` | The alert list shows **every** report of an alert, newest first, each with its status | **Fixed** + test `test_F13_…` |
| F-14 | **Reports stuck on "generating" forever** (RPT-0005, RPT-0018) | The app or a test was stopped while those reports were being drafted, so nothing ever finished them | New `mark_interrupted_reports()`: when the app **starts**, any report still on "generating" (none can really be running then) is set to `error` with the reason "interrupted…", and an audit row is written. The review page explains it. | **Fixed** + test `test_F14_…`. At start-up it printed: "Marked as interrupted: RPT-0005, RPT-0018" |
| F-15 | A compliance head or admin saw a review page without edit buttons and no reason why | Missing message | A blue "read-only" notice for non-analysts | **Fixed** + test `test_F15_…` |

**Cycle 4 regression run.** The real database was backed up first and restored afterwards, so the 9 Gemini reports are untouched.

| Test run | Cycle 3 | Cycle 4 |
|---|---|---|
| All pytest | 304 passed | **307 passed, 0 failed** (+3 tests) |
| C-11 tamper | 8 of 8 | **8 of 8** |
| `run_flow_and_security.py` | 19 of 19 | **19 of 19** |
| `compliance_check.py` (new) | — | Run 1: 58/64 (F-12 test mistakes, found F-13/F-14/F-15); after the fixes: **87 of 87** |
| Metrics page vs hand count | equal | **equal** (89%, 8 of 9; 2.00 tries) |

Evidence: `test_results/compliance_check_run1.txt`, `…run2.txt`, `…run3.txt`, `cycle4_*`.

**App code changed in Cycle 4:**
- `app/web.py`: alert list; `mark_interrupted_reports`
- `app/templates/alerts.html`
- `app/templates/review.html`
- `tests/test_web.py`: +3 tests

**Not changed:** analysts can still generate a report for an old, already-filed alert (A-0901: RPT-0019 was made that way). That's recorded as **O-12** for the user to decide, because it would be a new rule, not a bug fix.

### 2.6c Cycle 5: keep working when Google is busy (2026-12-03)
The user asked to "make 100 percent working application". The real runs of B-1…B-3 went through the web app's own Generate button (new `tests/phase4/web_real_smoke.py`) and **all failed on Google's side**:
- A-1006: timeout
- A-1007 and A-1008: 503

A test call to every model at that time: all "flash" models gave **503**; only `gemini-3.5-flash-lite` answered.

| # | Failure | Fix (the user chose "Add backup model") | Status |
|---|---|---|---|
| F-16 | When the one configured model is overloaded, no report can be made | `model_client.py`: if the main model is still busy (429/503) **or times out** after its retries, try `GEMINI_FALLBACK_MODEL` (in `.env`: `gemini-3.5-flash-lite`) **once**. A bad key or a missing model does **not** use the backup. `loop.py` now records the model that **really answered** each attempt in `loop_runs`. All 11 checks still verify every claim. | **Fixed** + 7 tests |
| F-17 | A short internet drop ("Could not reach Gemini") stopped the report at once (RPT-0024, RPT-0025) | A connection error now waits and retries like a busy reply (20 s, 40 s), then gives a clear message | **Fixed** + 2 tests. G-1 now sets the waits to 0, so the test doesn't really wait 60 s |

**Real runs after F-16** (the same 3 cases, through the web app):
- The backup model **did answer**: A-1006 and A-1008 attempt 1 came from `gemini-3.5-flash-lite`.
- The checks caught its mistakes (times written in the wrong form; "alert raised" as an event) and sent them back. **Loop A works with the backup too.**
- The next attempts then failed on Google's side: an internet drop (A-1006, A-1007, which led to F-17), and the **free daily quota** (A-1008: 429 on both models).

So **B-1…B-3 with a real model are still not completed**, and AC-8 stays **Partly met**. Evidence: `test_results/web_real_smoke*.txt/json`.

**Cycle 5 regression run** (the real database was backed up and restored):

| Test run | Cycle 4 | Cycle 5 |
|---|---|---|
| All pytest | 307 | **316 passed, 0 failed** (+9 tests) |
| C-11 tamper | 8 of 8 | **8 of 8** |
| `run_flow_and_security.py` | 19 of 19 | **19 of 19** |
| `compliance_check.py` | 87 of 87 | **108 of 108** (more reports in the database now) |

**What "100% working" can and can't mean here:**
- Every part of the app that runs on this PC passes all its tests.
- When Google refuses, the app always:
  - says why
  - invents nothing
  - lets the analyst try again
- What is outside the app's control:
  - Google's free tier: 20 requests per model per day, and **every busy retry counts**
  - Google's overload
  - this PC's internet connection

  For reliable daily use, a paid Gemini plan (O-10) or a local model (Ollama, not built) is needed.

### 2.6d Cycle 6: clearer errors and a tidy alert list (2026-12-07)
The user asked why so many reports showed "error", then said: "make them working and do the changes".

**Why the 17 old reports were "error":** none failed a check or contained a wrong fact. Each one could not be finished:
- 2 because the app was stopped mid-way (RPT-0005, RPT-0018)
- 15 because Gemini did not answer usably: timeout, 503 overload, 429 quota or an internet drop

| # | Failure | Fix | Status |
|---|---|---|---|
| F-18 | When the free **daily** quota was used up, the message still said "Wait a minute and try again". That is wrong advice, and the app also wasted 2 more requests retrying | `model_client.py`: a 429 whose details name a **per-day** quota (e.g. `GenerateRequestsPerDayPerProjectPerModel-FreeTier`) is **not retried**. It goes straight to the backup model, and the message says the daily quota is used up and when it resets (midnight US Pacific = about 1:30 PM India time). A per-minute 429 still waits and retries as before | **Fixed** + 3 tests |
| F-19 | The alert list mixed failed tries in with good drafts, so it looked broken | `alerts.html`: working reports are shown first (newest first). Tries that failed to generate are folded under "N failed tries". The review page of a failed try now says **"Problem reaching the AI model:"** plus the real reason, and "Nothing was invented" | **Fixed** + 2 tests (F-13's order check was updated on purpose) |

**Data clean-up (the user agreed):**
- The 17 old error reports (RPT-0005, RPT-0011…RPT-0026) and their `loop_runs` rows were deleted.
- Backup first: `data/backups/fraud_poc_before_cleanup_2026-12-07.db`.
- The `audit_log` keeps a `cleanup_error_reports` row listing every removed ID.
- **Effect:** the Metrics page no longer counts those failed tries. The real-model numbers in 2.3/2.4 were measured before the clean-up and are unchanged.

**Real Gemini again (A-1004…A-1008, through the web app):**
- A-1004 (RPT-0029) and A-1005 (RPT-0030): **503 on both** `gemini-3.5-flash` and the backup `gemini-3.5-flash-lite`, 3 tries each. Google was overloaded. The app stopped safely and invented nothing.
- The remaining 3 runs were stopped by me, because Google was still overloaded.
- Evidence: `test_results/web_real_smoke_2026-12-07.txt`.

**Offline demo mode (my recommendation, the user agreed):**
- The app was restarted with `MODEL_PROVIDER=offline` (the built-in stand-in model, not AI).
- Drafts RPT-0031…RPT-0035 were made for A-1004…A-1008 through the app's own Generate button.
- **5 of 5 passed all checks on try 1 and matched the expected facts.**
- They are recorded honestly: `loop_runs.model_name` = "fake-model (offline demo, not AI)".
- Evidence: `test_results/web_offline_smoke_2026-12-07.json`.
- **This does not complete B-1…B-3 with a real model**, so AC-8 stays **Partly met**.

**Cycle 6 regression run:**

| Test run | Cycle 5 | Cycle 6 |
|---|---|---|
| All pytest | 316 | **321 passed, 0 failed** (+5 tests) |
| C-11 tamper, `run_flow_and_security.py` | 8/8, 19/19 | **Not re-run.** C-11 reloads the dummy data, and the flow script needs its own offline app. Neither tests the changed parts beyond what pytest covers |
| `compliance_check.py` | 108 of 108 | **Not re-run.** Its fixed expectations name RPT-0011, which the clean-up removed, so it must be updated first |

**Advice to the user:**
- For a demo: offline mode always works.
- For real AI reports: turn on billing in Google AI Studio and run at a quieter time.
- Long term: a local model (Ollama).

### 2.7 Final acceptance check (2026-12-02)
| AC | Result | Evidence |
|---|---|---|
| AC-1 Evidence collected by alert ID only | **Met** | U-1 (`test_collector`), S-5; the real runs had no forbidden IDs (`no_forbidden_ids` ok in 10 of 10) |
| AC-2 Timeline in time order | **Met** | U-1 (`test_timeline`), C-8 |
| AC-3 Every template section filled | **Met** | C-7, A-8 (fake model), plus **10 of 10 real-Gemini reports passed `sections_complete`** |
| AC-4 Every source exists and belongs to the alert | **Met** | C-3, C-4, S-5, real runs (`source_exists`, `same_case_only` passed on every final report) |
| AC-5 Totals and dates match exactly | **Met** | C-1, C-2, C-11; real runs: totals and first/last times matched the expected facts in 10 of 10 |
| AC-6 Exact error sent back; retry recorded | **Met** | C-1…C-11, M-1; real runs: 8 first drafts failed, each fixed on a later attempt, all recorded in `loop_runs` and `runs/` |
| AC-7 Needs manual attention after 3 tries | **Met** | G-3, U-1 (`test_loop`). Not triggered by the real model (0 of 10 needed it) |
| AC-8 Every broken case caught | **Partly met** | Caught with the fake model (C-4, U-1, C-11). **B-1…B-3 with real Gemini: NOT RUN** (F-11 quota) |
| AC-9 No filing without approval | **Met** | A-9, U-1 (`test_web::test_file_only_after_approval`) |
| AC-10 Edits and reasons saved | **Met** | A-4, A-6 |
| AC-11 Model swap needs one file only | **Partly met** | One model file; switching Gemini models needed only `.env` (F-3, F-8, F-10). No second provider to prove a full swap (Ollama not built) |
| AC-12 Runs locally with the documented commands | **Met** | Every command in section 6, including the real-Gemini path, was run on this PC |

**Total: 10 Met, 2 Partly met, 0 Not met.**

**Requirement status changes** in `docs/01-requirements.md`:
- FR-5 → **Done**: 10 real Gemini drafts passed all checks and matched the expected facts.
- AC-12 → **Done**.
- AC-11 stays **Partly done**.
- AC-8 stays **Done** in that table, because its rule is "code + passing test", and the fake-model tests do pass. The Phase 4 acceptance check above is stricter: **Partly met** until B-1…B-3 run with the real model.

### 2.8 Tests added after Phase 4 (Steps 8A–8C, 2026-12-08 to 2026-12-15)
These steps were development work (see `docs/03-development.md`), but each one added tests and re-ran the full suite:

| Step | What was tested | New tests | Full suite |
|---|---|---|---|
| 8A | Case page, Generate guard (409, no empty report), "draft exists" question, search and filters, role links (metrics, admin audit log), "filed" database trigger | 21 in `tests/test_step8a.py` (+2 updated) | **342 passed** |
| 8B | Generate refused for closed and filed alerts (fixes O-12) | 3 in `tests/test_step8a.py` | **345 passed** |
| 8C | Plain-words failure reasons, REJECTED box, reason lines, long reasons shortened, `<script>` shown as text | 7 in `tests/test_step8c.py` | **352 passed** |

Each step was also checked by hand in the running app on the real data. C-11, `run_flow_and_security.py` and `compliance_check.py` were **not re-run** after these steps (see section 8).

## 3. Why we did it this way
- **Plan first, then run:** every test has an expected result *before* it runs, so a result can't be bent to fit.
- **Whole-loop tests for every check and every case:** they prove each check catches its mistake *inside the real loop*, not just alone.
- **Testing the running app over HTTP:** this tests what a user really gets: login, cookies, form tokens, file downloads.
- **Real requests for no-internet and bad-key tests:** this proves the error messages work on the real network path, without touching your `.env`.
- **"Not run" is written as Not run:** a missing test must never look like a passed one.
- **Fixes wait for approval:** in testing, fixing a test to make it pass can hide a real problem, so a person decides.

## 4. Files created or changed
| File | What it does |
|---|---|
| `docs/04-testing.md` | This file: the plan, results, failures, cycles and acceptance check |
| `tests/test_check_catching.py` | C-1…C-10: 10 kinds of mistake × 8 cases, each through the whole loop (fake model) |
| `tests/test_failure_behaviour.py` | G-1, G-3, G-4a, G-4b, G-5 (no real model) |
| `tests/phase4/run_flow_and_security.py` | A-1…A-10, S-1…S-8, G-2 against the running web app |
| `test_results/` | Raw evidence: `U-1_pytest.txt`, `C_and_G_pytest.txt`, `C-11_tamper.txt`, `flow_security_output.txt`, `flow_security.json`, `metrics_page.html`, `metrics_by_hand.txt`, `exports/` (the 8 exported files) |
| `docs/00-progress-log.md` | Step 11 entry |
| `tests/phase4/run_e2e.py` | Group c: runs cases through the real loop with the real model and compares the result with `data/expected/`. Options: `--runs`, `--cases`, `--pause`, `--keep-db`, `--batch` |
| `tests/phase4/compare_expected.py` | Compares one final report with the expected facts of its case (F-7 rule for the flagged count) |
| `tests/phase4/compliance_check.py` | Cycle 4: compliance-head walk-through against the running app. Usage: `.\.venv\Scripts\python tests/phase4/compliance_check.py data/fraud_poc.db`. Some expectations (RPT-0011, "8 of 9") match the database as of 2026-12-03 |
| `tests/phase4/recompare.py` | Re-checks every saved real-model report (batches 1–5) without calling the model |
| `tests/test_model_client.py` | +1 test for F-4, +5 tests for F-9 |
| `test_results/e2e*`, `metrics_by_hand_real.txt`, `final_pytest.txt`, `cycle*_*` | Evidence of the real runs, the metrics hand-check and the regression runs |
| `.env` (by script only, nothing printed) | `GEMINI_MODEL` (F-3 → 3.8, F-8 → 3.6, F-10 → 3.5-flash), `MODEL_TIMEOUT_SECONDS=180` (F-6) |
| `.env.example` | Key line emptied (F-5; the template had a real key pasted into it 3 times, and was emptied each time) |
| `docs/01-requirements.md` | FR-5 and AC-12 → Done |
| `app/model_client.py` (Cycle 6) | F-18: the daily quota is not retried, and its message gives the reset time |
| `app/templates/alerts.html`, `app/templates/review.html`, `app/static/style.css` (Cycle 6) | F-19: failed tries folded; a clear "Problem reaching the AI model" message |
| `tests/test_model_client.py`, `tests/test_web.py` (Cycle 6) | +3 tests for F-18, +2 for F-19, F-13's order check updated |
| `tests/phase4/run_e2e.py` (Cycle 6) | The new "DAILY quota" message counts as a busy error |
| `data/backups/fraud_poc_before_cleanup_2026-12-07.db` | The database before the 17 error reports were removed |
| `tests/test_step8a.py`, `tests/test_step8c.py` (Steps 8A–8C) | 31 tests for the case page, Generate guard, roles, "filed" trigger, open-alerts-only rule and failure/rejection reasons (see 2.8) |

**App code changed:** `app/model_client.py` only:
- F-4: Google's reason is shown for a 404
- F-9: retry on 429/503

Both changes were approved and tested.

## 5. How the loop engineering is used in this phase
- **Build loop (the heart of this phase):** test → record → find the cause → fix (after approval) → re-test everything → record the numbers before and after. That was Cycles 0–3 (F-1…F-9) plus F-10. The real-model batches then measured how good the first draft is, which gives the evidence for prompt v4 (O-9).
- **Loop A:** group b proves every check catches its mistake and the loop then fixes it (C-1…C-11). G-3 proves an unfixable reply ends as "needs manual attention" and is never guessed.
- **Loop B:** A-4 and A-6 prove edits and rejections are saved with before/after text, category and reason. A-10 proves they're audited.

## 6. How to run or test it
From the project folder, `C:\Users\banty\OneDrive\Desktop\fraud-report-generator`:

```powershell
# U-1: all unit tests (today: 352 passed)
.\.venv\Scripts\python -m pytest -q

# C-1...C-10 and G-1, G-3, G-4a, G-4b, G-5
.\.venv\Scripts\python -m pytest -v tests/test_check_catching.py tests/test_failure_behaviour.py

# C-11: tamper mode for every case (offline model)
.\.venv\Scripts\python app/load_dummy_data.py
foreach ($c in "A-1001","A-1002","A-1003","A-1004","A-1005","A-1006","A-1007","A-1008") { .\.venv\Scripts\python app/run_loop.py $c --offline --tamper }

# A-1...A-10, S-1...S-8, G-2: start the app in one window ...
$env:MODEL_PROVIDER = "offline"
.\.venv\Scripts\python app/web.py
# ... and run the script in a SECOND PowerShell window:
cd C:\Users\banty\OneDrive\Desktop\fraud-report-generator
.\.venv\Scripts\python tests/phase4/run_flow_and_security.py
```

**M-1** (metrics vs hand count): log in as `compliance1` / `demo-compliance-1`, open **Metrics**, then compare with:
```powershell
.\.venv\Scripts\python -c "import sqlite3; c=sqlite3.connect('data/fraud_poc.db'); print('first attempts failed:', c.execute('SELECT COUNT(*) FROM loop_runs WHERE attempt_no=1 AND result NOT IN (?,?)', ('passed','model_error')).fetchone()[0]); print('attempts:', c.execute('SELECT COUNT(*) FROM loop_runs WHERE result != ?', ('model_error',)).fetchone()[0]); print('reports:', c.execute('SELECT COUNT(DISTINCT report_id) FROM loop_runs').fetchone()[0])"
```
**E-1…E-8 and B-1…B-3 (real Gemini, uses your free daily quota: about 7–10 reports per model per day):**
```powershell
# the cases that still have no completed real run (B-1 = A-1006, B-2 = A-1008, B-3 = A-1007):
.\.venv\Scripts\python tests/phase4/run_e2e.py --keep-db --batch b6 --runs 1 --cases A-1006 A-1007 A-1008
# re-compare every saved report with the expected facts (no model calls):
.\.venv\Scripts\python tests/phase4/recompare.py
```
Use a new `--batch` label each time, so earlier results are never overwritten.

## 7. Words I should know
| Word | Meaning |
|---|---|
| **Test plan** | The list of tests written *before* running them, each with its input and expected result. |
| **Unit test** | A small automatic test of one piece of code. |
| **End-to-end (E2E) test** | A test of the whole chain, from alert to finished report, with the real parts. |
| **Pass / Fail / Not run** | It did what was expected / it didn't / it couldn't be run (and must never be counted as a pass). |
| **Cycle (build loop)** | One round of fix → re-test everything → record the numbers before and after. |
| **Regression** | Something that worked before but breaks after a change. That's why *all* earlier tests are re-run after every fix. |
| **Open issue** | A known problem that can't be fixed now, recorded with its impact. |
| **Acceptance check** | Going through the "we are done when…" list and marking each Met / Partly met / Not met, with evidence. |
| **Smoke test** | A quick check that the app starts and the main path works. |
| **Evidence** | Saved output (files, logs, screenshots) that proves a result. |

## 8. What comes next
1. ~~Cycle 1: the test-script fixes F-1 and F-2, then a full re-run.~~ Done.
2. ~~Cycles 2–3 and the real-Gemini batches 1–5.~~ Done: 10 completed real runs, all passed and matched; 15 stopped by Google.
3. **When the free quota resets** (next day): run B-1…B-3 and A-1004/A-1005 with the command in section 6, then add the rows to 2.3.
4. **Decisions for you** (none applied): O-9 prompt v4, O-11 retry on timeout, and O-10 paid plan vs. free tier.
5. ~~O-12: reports for already-filed alerts.~~ **Fixed in Step 8B** (2026-12-11): Generate works only for open alerts.
6. **Re-run the app-level scripts** after Steps 8A–8C: C-11, `run_flow_and_security.py` and `compliance_check.py` (its expectations still name RPT-0011, which was removed in the 2026-12-07 clean-up, so it must be updated first).
7. **Security:** delete the older Gemini keys in Google AI Studio. The current key also appeared in the template once, so replacing it is safest. Keep the key only in `.env`.
6. Then Phase 5 (Deployment).
