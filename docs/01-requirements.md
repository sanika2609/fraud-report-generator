# Phase 1: Requirements

## 1. What this phase is
Requirements are the list of **what** the app must do and **how well** it must do it, written down before any design or code. They are also how we will judge whether the project is finished.

## 2. What we did in this project
1. Wrote down the problem: after a fraud alert, an analyst spends a lot of time collecting evidence and writing the report by hand.
2. Set the limit of the app: it **drafts reports**. It does **not** detect fraud.
3. Listed the functional requirements (what it does), the non-functional requirements (how well and under which limits), and the data requirements.
4. Described the three loops (loop engineering).
5. Wrote acceptance criteria, which are clear tests that tell us when we are done.

### 2.1 Functional requirements (what the app does)
| ID | Requirement |
|---|---|
| FR-1 | The app starts from **one fraud alert**, picked by its alert ID. The alert itself comes from the bank's existing fraud system. |
| FR-2 | The app **collects all evidence** for that alert: transactions, KYC/AML data, device/IP/location data and audit logs. |
| FR-3 | Case data is fetched with **SQL queries filtered by alert ID**, so no other case's data can leak in. |
| FR-4 | The app **builds a timeline** of all events in time order. |
| FR-5 | The app asks the model (Gemini) to **draft the report** in a **fixed template**. |
| FR-6 | The model must return every claim as **structured JSON**, and each claim must carry the **source IDs** (for example `txn_id`, `log_id`) it is based on. |
| FR-7 | **Python code (not the model)** checks every claim against the original data (see section 5). |
| FR-8 | If a check fails, the **exact error message** is sent back to the model to fix. The app tries **at most 3 times**. |
| FR-9 | After 3 failed tries, the report is marked **"needs manual attention"**. |
| FR-10 | The analyst can **view, edit and approve** the draft in a web page. |
| FR-11 | A report can only be **filed after approval**. Nothing is filed automatically. |
| FR-12 | The app **saves analyst feedback**: what was changed, in which section, and why. |
| FR-13 | Every check-loop attempt is **recorded** (attempt number, which checks passed or failed, and the errors) so results can be measured. |
| FR-14 | (Later) Guidelines and past reports can be searched with ChromaDB to help the draft. Case data never goes into ChromaDB. |

### 2.2 Non-functional requirements (how well, and under which limits)
| ID | Requirement |
|---|---|
| NFR-1 | **Runs locally only**, on Windows with PowerShell. No deployment to servers. |
| NFR-2 | Python 3.10, Flask, SQLite, plain HTML/CSS/JS. |
| NFR-3 | **Swappable model:** all model calls live in **one file**, so Gemini can be replaced by changing only that file. |
| NFR-4 | **Accuracy over passing:** the system must never guess or make up data to pass a check. If unsure, flag it for a human. |
| NFR-5 | **Human in control:** a human approves every report. |
| NFR-6 | **Traceable:** every claim in a report can be traced back to a source ID in the database. |
| NFR-7 | **Separation:** the report template and the checks are in separate files from the main code. |
| NFR-8 | **Readable:** simple code with short comments, so a beginner can follow it. |
| NFR-9 | **Dummy data only.** No real customer or bank data. |
| NFR-10 | **No model training.** Feedback improves templates, prompts and checks only. |

### 2.3 Data requirements
| Data | What it holds | Used for |
|---|---|---|
| Alert | Alert ID, customer, alert type, reason, time raised | Starting point of every case |
| Customer | Name, account, basic profile | Names and IDs in the report |
| Transactions | Time, amount, direction, channel, counterparty | Money flow, totals, timeline |
| KYC/AML | KYC status, risk category, PEP/sanctions flags, notes | Customer risk background |
| Device / IP / location / audit logs | Logins, device changes, IP, city, country, results | Timeline, unusual access |
| Reports | Drafts, approved and filed versions | Review and approval |
| Analyst feedback | What was changed and why | Feedback loop |
| Loop runs | Each check attempt and its errors | Measuring quality (build loop) |

Rules for data:
- All data is **dummy** (made up by us for testing and clearly fake).
- Every piece of case data is linked to an **alert ID** and fetched only through it.
- Every case record has a **unique ID** so it can be used as a source ID.

### 2.4 Report template (required sections)
The exact template will be written in `report_template/` during development. It must have these 8 sections (full details are in `docs/02-design.md`, section 2.5):
1. Case summary
2. Customer profile and KYC status
3. Timeline of suspicious transactions
4. Device / IP / location evidence
5. AML flags and earlier alerts
6. Findings and risk rating (the rating is suggested by the model and decided by the analyst)
7. Recommended action (suggested by the model and decided by the analyst)
8. Evidence references

There is also a short **2-page investigation note** version with the same sections, condensed.

## 3. Why we did it this way
- Writing requirements first stops us from building the wrong thing.
- Giving every requirement an ID (FR-1, NFR-1) lets us point to it later in design and tests.
- The "no fraud detection" limit keeps the project small and safe: the bank already has a detection system.
- Making normal Python code check the model's work matters because language models can sound confident and still be wrong. Code is predictable.
- A human approval step matters because a fraud report can affect a real person. A person must stay responsible for it.

## 4. Files created or changed
| File | What it does |
|---|---|
| `docs/01-requirements.md` | This file. The full list of requirements, plus (Step 10) the status table at the end. |

## 5. How the loop engineering is used in this phase
We wrote the **requirements** for each loop here. The design (phase 2) explains *how* they will be built.

**Loop 1: report check loop**
1. The model returns claims as JSON, each with source IDs.
2. Python checks every claim:
   - **Source ID exists:** every ID the model cites is really in the database.
   - **Numbers and totals:** sums and counts are recalculated from the data and must match.
   - **Dates and times:** must match the database exactly.
   - **Timeline order:** events must be in time order.
   - **Only this case:** every source ID must belong to this alert.
   - **Names and IDs exact:** customer names, account numbers and IDs must match character for character.
   - **All sections present:** every template section must be filled in.
3. If any check fails, the exact error (for example *"Claim 4: total says 52,000 but the data adds up to 25,000"*) is sent back to the model.
4. At most **3 tries**. Then the report is marked **"needs manual attention"**. The system never guesses to pass.

**Loop 2: analyst feedback loop**
- Save every analyst edit: the section, the old text, the new text and the reason.
- Use this feedback to improve the **template, the prompts and the checks**. We do not train the model.

**Loop 3: build loop**
- Make dummy test cases, both good ones and **deliberately broken** ones (wrong total, wrong date, data from another case, missing section and so on).
- Run them and **measure** the results: how many passed on try 1, 2 or 3, how many were flagged, and whether every broken case was caught.

## 6. How to run or test it
There is no code yet. To read this file in VS Code:
```powershell
cd C:\Users\banty\OneDrive\Desktop\fraud-report-generator
code docs\01-requirements.md
```

### Acceptance criteria (how we will know the project works)
| ID | We are done when… |
|---|---|
| AC-1 | For a good dummy alert, the app collects all four kinds of evidence using only that alert's ID. |
| AC-2 | The timeline shows all events in correct time order. |
| AC-3 | The draft report has every template section filled in. |
| AC-4 | Every claim in the report has at least one source ID that exists and belongs to this alert. |
| AC-5 | All totals and dates in the report match the database exactly. |
| AC-6 | When a check fails, the exact error is sent back to the model, and the retry is recorded in `loop_runs`. |
| AC-7 | After 3 failed tries, the report is marked "needs manual attention" and is not shown as a normal draft. |
| AC-8 | Every deliberately broken test case is caught by at least one check. |
| AC-9 | A report cannot be filed unless an analyst has approved it. |
| AC-10 | Analyst edits and reasons are saved in `analyst_feedback`. |
| AC-11 | Changing the model only needs changes in the single model-call file. |
| AC-12 | Everything runs on a local Windows PC using the commands in the docs. |

## 7. Words I should know
| Word | Meaning |
|---|---|
| **PoC (proof of concept)** | A small working version built to show an idea can work. It is not the final product. |
| **SDLC** | Software Development Life Cycle: the phases a software project goes through, from requirements to maintenance. |
| **Fraud alert** | A warning raised by the bank's fraud system that an account or transaction looks suspicious. |
| **KYC** | Know Your Customer: checks that prove who a customer is (ID documents, address). |
| **AML** | Anti-Money Laundering: checks and rules to stop criminal money being moved through the bank. |
| **PEP** | Politically Exposed Person: someone in an important public role, who needs extra checks. |
| **Sanctions** | Official lists of people or companies that banks must not deal with. |
| **Functional requirement** | Something the app must *do*. |
| **Non-functional requirement** | How well the app must work, or a limit it must follow (speed, safety, where it runs). |
| **Acceptance criteria** | Clear pass/fail tests that show a requirement is met. |
| **JSON** | A simple text format for structured data, for example `{"amount": 5000}`. |
| **Source ID** | The unique ID of the database record a claim is based on, for example `TXN-0007`. |
| **Model / LLM** | The AI (here, Gemini) that writes the draft text. |
| **Analyst** | The bank employee who investigates the case and owns the final report. |
| **Dummy data** | Made-up test data that looks realistic but belongs to no real person. |

## 8. What comes next
Phase 2 (Design): decide how the app is built, including the flow, the folders and the database tables. See `docs/02-design.md`.

---

## Appendix: Requirement status after development (Step 10, 2026-12-01)
**The rule used:** a requirement is **Done** only if I can point to the code **and** a test that passes. All 213 tests passed on 2026-12-01 (`.\.venv\Scripts\python -m pytest -q`).
- **Partly done** means part of it is missing, or it was only tested with a fake model.
- **Partly done (by design)** means the requirement is about something the app *doesn't* contain (like training code), which no automated test can prove.
- Test names below are in the form `file::test`.

### Functional requirements
| ID | Status | Note | Code | Passing test(s) |
|---|---|---|---|---|
| FR-1 | **Done** | Starts from one alert ID; unknown IDs give a clear error | `app/collector.py`, `app/web.py` (generate) | `test_collector::test_unknown_alert_gives_clear_error`, `test_web::test_generate_creates_report_and_loop_runs` |
| FR-2 | **Done** | Collects alert, customer, KYC/AML, transactions, device/IP/location and audit logs, plus earlier alerts | `app/collector.py` | `test_collector::test_flagged_transaction_count_and_ids[*]`, `test_collector::test_customer_identity_and_earlier_alerts[*]`, `test_collector::test_nothing_invented_record_counts_match_database` |
| FR-3 | **Done** | Plain SQL filtered by `alert_id` AND `customer_id`, plus a re-check of every row | `app/collector.py` | `test_collector::test_lookalike_case_returns_no_records_from_the_other_customer[*]`, `test_collector::test_every_record_keeps_its_id_and_belongs_to_this_case[*]` |
| FR-4 | **Done** | All events sorted by time, then by ID (repeatable) | `app/timeline.py` | `test_timeline::test_timeline_is_in_time_order[*]`, `test_timeline::test_events_at_the_same_time_always_come_out_in_the_same_order` |
| FR-5 | **Done** (Step 11, 2026-12-02) | Drafting with the real Gemini model was tested in Phase 4: **10 real runs** (gemini-3.8/3.6-flash, cases A-1001…A-1003) all passed the 11 checks within 3 tries and matched the expected facts. Cases A-1004…A-1008 had no completed real run (Google overload, then the free-tier quota), see `docs/04-testing.md` 2.3 | `app/model_client.py`, `app/prompt_builder.py`, `app/generator.py`, `prompts/report_prompt.txt`, `report_template/full_report_v1.json` | `test_generator::*` (fake replies), `test_model_client::*` (fake web answers), `test_prompt_builder::test_prompt_lists_every_template_section_and_action` |
| FR-6 | **Done** | The JSON claim format with source IDs is required by the prompt and enforced by the `format` check | `prompts/report_prompt.txt`, `checks/report_checks.py` | `test_generator::test_valid_json_reply_is_parsed`, `test_checks::test_format_catches_missing_field_and_duplicate_id` |
| FR-7 | **Done** | 11 plain-Python checks, no model | `checks/report_checks.py` | `test_checks::*` (pass and fail for every check), `test_guidance_checks::*` |
| FR-8 | **Done** | The exact errors and the previous report are sent back; at most 3 attempts | `app/loop.py`, `prompts/fix_prompt.txt` | `test_loop::test_wrong_total_fixed_on_attempt_2_passes`, `test_loop::test_never_fixed_stops_after_3_with_needs_manual_attention` |
| FR-9 | **Done** | After 3 failed attempts → `needs_manual_attention`, errors kept and shown (since Step 8C also in plain words, with a short reason line on the Alerts page) | `app/loop.py`, `app/web.py`, `checks/check_explanations.py` | `test_loop::test_never_fixed_stops_after_3_with_needs_manual_attention`, `test_web::test_needs_manual_attention_report_shows_failed_checks`, `test_step8c::test_needs_manual_attention_shows_plain_words` |
| FR-10 | **Done** | The review screen shows the draft and evidence; the analyst edits by section and approves | `app/web.py`, `app/templates/review.html`, `app/renderer.py` | `test_web::test_edit_creates_feedback_with_before_and_after`, `test_web::test_approve_sets_approved_and_writes_audit` |
| FR-11 | **Done** | File is refused unless approved; nothing is filed automatically. Since Step 8A a **database trigger** also refuses `filed` without an approved report | `app/web.py` (`file_report`), `app/db_setup.py` (triggers) | `test_web::test_file_only_after_approval`, `test_step8a::test_alert_cannot_be_filed_without_an_approved_report` |
| FR-12 | **Done** | Every edit and rejection is saved with section, before/after, category, reason, analyst, time | `app/web.py`, `app/show_feedback.py` | `test_web::test_edit_creates_feedback_with_before_and_after`, `test_web::test_reject_without_reason_is_refused`, `test_renderer::test_feedback_summary_groups_by_section_and_category` |
| FR-13 | **Done** | Every attempt is in `loop_runs` (attempt, passed/failed counts, errors, result, times, duration) | `app/loop.py` | `test_loop::test_every_attempt_is_saved_in_loop_runs` |
| FR-14 | **Done** | ChromaDB search over guidelines and past reports; case data never stored there; guidance never accepted as evidence | `app/vector_store.py`, `checks/report_checks.py` | `test_vector_store::test_clear_question_returns_the_expected_document`, `test_vector_store::test_guidance_store_never_contains_case_data`, `test_guidance_checks::test_case_fact_citing_only_a_guidance_document_fails` (tests use fake embeddings; the real local model was run by hand in Step 9) |

### Non-functional requirements
| ID | Status | Note | Code | Passing test(s) |
|---|---|---|---|---|
| NFR-1 | **Done** | The web app listens on `127.0.0.1` only; no deployment code exists; everything runs on this Windows PC | `app/web.py` | The full suite passes on this Windows PC (213 tests on 2026-12-01; 352 on 2026-12-15) |
| NFR-2 | **Done** | Python 3.10.11, Flask 3.0.3, SQLite, plain HTML/CSS/JS (no front-end framework) | `requirements.txt`, `app/templates/`, `app/static/` | `test_web::*` run the real Flask app on SQLite |
| NFR-3 | **Partly done** | All model calls are in one file, but the second option (Ollama) is **not built** — only a placeholder message | `app/model_client.py` | `test_model_client::test_ollama_not_built_yet` (shows it is a placeholder) |
| NFR-4 | **Done** | Gaps marked, not filled; invalid JSON never guessed; a never-fixed report stops at 3 tries and is not approved | `app/collector.py`, `app/generator.py`, `app/loop.py` | `test_collector::test_missing_matching_log_is_marked_not_guessed`, `test_generator::test_invalid_reply_gives_clear_error_and_no_guess`, `test_loop::test_never_fixed_stops_after_3_with_needs_manual_attention` |
| NFR-5 | **Done** | Only an analyst's Approve click sets `approved`; the analyst must choose their own rating and action | `app/web.py`, `app/loop.py` | `test_web::test_non_analyst_cannot_approve`, `test_web::test_approve_needs_analyst_decisions`, `test_web::test_failed_report_needs_manual_tick_to_approve` |
| NFR-6 | **Done** | Every statement keeps its source IDs (clickable on screen, printed in exports); section 8 lists every cited record | `app/renderer.py`, `app/exporter.py`, `app/static/review.js` | `test_renderer::test_statements_keep_their_source_ids`, `test_renderer::test_evidence_references_list_every_cited_id`, `test_exporter::test_word_export_has_every_section_in_template_order_with_source_ids` |
| NFR-7 | **Done** | The template is in `report_template/`, the checks in `checks/`, apart from `app/` | `report_template/*`, `checks/*` | `test_renderer::test_every_template_section_is_built_in_order` (reads the template file), `test_checks::*` (import from `checks/`) |
| NFR-8 | **Partly done (by design)** | Short functions with comments, aimed at a beginner. Readability is a human judgement; no test can prove it. | all files | — (needs a human review) |
| NFR-9 | **Partly done (by design)** | All data is made up and marked fake (accounts `9999…`, `@example.com`, documentation IP ranges, "(dummy)" addresses, "FICTIONAL" documents). No test checks this automatically. | `data/cases/`, `data/knowledge/` | — (no automated test) |
| NFR-10 | **Partly done (by design)** | No training code exists; feedback is only reported (`show_feedback.py`) for people to act on. An absence can't be proven by a test. | `app/show_feedback.py` | — (no automated test can prove an absence) |

### Acceptance criteria
| ID | Status | Note | Passing test(s) |
|---|---|---|---|
| AC-1 | **Done** | All four kinds of evidence, using only the alert's ID | `test_collector::test_flagged_transaction_count_and_ids[*]`, `test_collector::test_every_record_keeps_its_id_and_belongs_to_this_case[*]` |
| AC-2 | **Done** | Correct time order | `test_timeline::test_timeline_is_in_time_order[*]` |
| AC-3 | **Done** | Every template section is filled in, enforced by `sections_complete` | `test_checks::test_sections_catches_missing_and_empty_section`, `test_renderer::test_every_template_section_is_built_in_order` |
| AC-4 | **Done** | Every source exists and belongs to this alert | `test_checks::test_source_exists_catches_unknown_id`, `test_checks::test_same_case_catches_record_from_lookalike_customer` |
| AC-5 | **Done** | Totals and dates match the database exactly | `test_checks::test_numbers_match_catches_wrong_total`, `test_checks::test_dates_times_catches_wrong_time` |
| AC-6 | **Done** | The exact error is sent back, and the retry is recorded | `test_loop::test_wrong_total_fixed_on_attempt_2_passes`, `test_loop::test_every_attempt_is_saved_in_loop_runs` |
| AC-7 | **Done** | "Needs manual attention" after 3 tries, shown with a warning, not as a normal draft | `test_loop::test_never_fixed_stops_after_3_with_needs_manual_attention`, `test_web::test_needs_manual_attention_report_shows_failed_checks` |
| AC-8 | **Done** | Misuse of each broken case is caught: A-1006 invented value/login, A-1007 USD mixed with INR, A-1008 look-alike record/name | `test_checks::test_missing_data_case_fails_if_a_value_is_invented`, `test_checks::test_missing_data_case_fails_if_a_login_is_invented`, `test_checks::test_numbers_match_catches_usd_added_to_inr`, `test_loop::test_lookalike_case_fails_when_other_customers_record_is_cited` |
| AC-9 | **Done** | No filing before approval (app check + database trigger since Step 8A) | `test_web::test_file_only_after_approval`, `test_step8a::test_alert_cannot_be_filed_without_an_approved_report` |
| AC-10 | **Done** | Edits and reasons are saved | `test_web::test_edit_creates_feedback_with_before_and_after` |
| AC-11 | **Partly done** | Model calls are in one file, but no second model exists yet to prove a swap (see NFR-3) | `test_model_client::test_ollama_not_built_yet` |
| AC-12 | **Done** (Step 11, 2026-12-02) | Tests, scripts, the web app and the real-Gemini path were all run on this Windows PC with the documented commands | full suite (304 tests), `tests/phase4/run_e2e.py`, `tests/phase4/run_flow_and_security.py` |

**Summary:** 13 of 14 FR Done, 1 Partly done (FR-5). 6 of 10 NFR Done, 3 Partly done by design (NFR-8, 9, 10), 1 Partly done (NFR-3). 10 of 12 AC Done, 2 Partly done. Nothing is Not done, but the real-Gemini run and the Ollama option are the two real gaps.

**Update after Phase 4 testing (Step 11, 2026-12-02):** FR-5 → Done and AC-12 → Done (real Gemini runs, see `docs/04-testing.md`). Now **14 of 14 FR Done**; NFR unchanged; **11 of 12 AC Done**, 1 Partly done (AC-11: no second model provider). Remaining gaps: Ollama not built; the real model not yet run on cases A-1004…A-1008 (free-tier quota).

**Update after Steps 8A–8C (2026-12-08 to 2026-12-15):** no status changed, but several requirements got stronger:
- **FR-11 / AC-9 (no filing before approval):** a SQLite trigger now refuses `filed` without an approved report, so even a code bug can't file one (Step 8A).
- **FR-1 (one alert at a time):** the server refuses a second Generate for an alert that is already running (409), and reports are made **only for open alerts** (Step 8B).
- **FR-9 / FR-12 (show failures and reasons):** the analyst now sees *why* a report failed or was rejected, in plain words, on the review page and the Alerts page (Step 8C).
- New screens: a read-only case page per alert and an admin-only Audit log page (Step 8A).
- The full suite is now **352 tests, all passing** (2026-12-15).

Still the same: 14 of 14 FR Done; NFR unchanged; 11 of 12 AC Done, 1 Partly done (AC-11: no second model provider).
