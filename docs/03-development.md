# Phase 3: Development

## 1. What this phase is
Development is where we turn the design into working files: code, data and scripts. We build in small steps, and each step can be run and checked before we start the next one.

## 2. What we did in this project

### Step 3 (2026-12-01): database and dummy data
1. **Created the database setup script** (`app/db_setup.py`). It creates one SQLite file, `data/fraud_poc.db`, with the 8 tables from `docs/02-design.md`.
2. **Wrote 8 dummy cases** as JSON files in `data/cases/`, one file per alert:

   | Alert | Kind | Type | What happens |
   |---|---|---|---|
   | A-1001 | Normal | Stolen phone | Phone stolen. The thief resets the UPI PIN with an OTP on the same phone and sends 4 UPI payments. |
   | A-1002 | Normal | Phishing | The customer typed an OTP on a fake page. A new browser adds a payee, raises the limit and sends 3 IMPS transfers. |
   | A-1003 | Normal | Account takeover | Night-time password reset and email change from Jaipur, then 3 large NEFT transfers. Has an earlier alert, A-0901. |
   | A-1004 | Normal | Card-not-present | 5 online card payments to an overseas site in 12 minutes, plus 1 declined attempt. |
   | A-1005 | Normal | Mule account | Money comes in from 5 people and goes straight out. Has an earlier alert, A-0902. |
   | A-1006 | **Broken (a)** | Missing data | TXN-0606 has **no matching login log**, and the KYC "last updated" date is **empty**. |
   | A-1007 | **Broken (b)** | Mis-total trap | An amount with paise (49,999.50), a **reversal** credit, and a **USD** payment mixed with INR. |
   | A-1008 | **Broken (c)** | Look-alike | Rohan **Mehra** looks like A-1003's Rohan **Mehta**: an account number one digit apart, the same payee, the same night, a near-identical IP. |

   Each case has an alert, a customer, a KYC/AML record, 6–9 transactions (normal and suspicious mixed) and 4–7 device/IP/location/audit log entries.
3. **Added 2 old "earlier alerts"** (A-0901 and A-0902). They give report section 5 something real to find.
4. **Wrote an "expected facts" file per case** in `data/expected/`. These are the correct answers that the checks will compare reports against later.
5. **Wrote the loader** (`app/load_dummy_data.py`). It wipes the database and fills it from the case files.
6. **Wrote the viewer** (`app/view_case.py`). It prints one case in a readable layout.
7. **Double-checked the dummy data** with a one-off script (not kept in the project). It found 0 problems: every expected number matches the case data, every running balance adds up, and no ID is used twice.
8. **Small design updates** in `docs/02-design.md`: the alert ID format is now `A-1001`, the ID rules are written down, and a new column `transactions.flagged_by_alert` was added.

### Step 4 (2026-12-01): evidence collector and timeline builder
1. **Wrote the collector** (`app/collector.py`). `collect_case("A-1001")` runs plain SQL queries for one alert and returns one dictionary:

   | Key | What it holds |
   |---|---|
   | `ok` | `True`, or `False` with an `error` message (e.g. "Alert A-9999 was not found.") |
   | `alert`, `customer` | The alert row and the customer row |
   | `kyc_aml` | The KYC/AML records of this case |
   | `transactions` | **Flagged** transactions only (the ones the fraud system put in the alert) |
   | `other_transactions` | The customer's normal transactions, for context |
   | `devices_logs` | Device, IP, location and audit events |
   | `earlier_alerts` | Older alerts of the **same customer** (ID, type, date, status only) |
   | `data_gaps` | Everything that is missing, each marked `"data not available"` |

2. **Kept only this case's data** in two layers:
   - every SQL query filters by **both** `alert_id` and `customer_id`
   - a safety check re-reads every returned row and stops with an error if any row belongs to another alert or customer
3. **Marked missing data, never guessed it:**
   - **Empty fields** are replaced by the text `"data not available"` and listed in `data_gaps`.
   - **Whole missing records** (no KYC, no logs, no flagged transactions) are also listed in `data_gaps`.
   - **Matching log:** each flagged debit gets a `matching_log_id`. It is the latest *successful* access event up to **60 minutes before** the transaction, with no logout of that device in between:

     | Payment channel | Access event that counts |
     |---|---|
     | card | `card_online_auth` |
     | ATM | `atm_card_used` |
     | UPI / IMPS / NEFT | `login` |

     If there is none, `matching_log_id` is `"data not available"`. This only links records; it does not judge fraud. Credits get `"not applicable (money received)"`.
4. **Wrote the timeline builder** (`app/timeline.py`). `build_timeline(case)` turns all transactions and all log events into one list, sorted by time. When two events share the same time, they are sorted by source ID, so the order is always the same.
5. **Wrote a script to see it** (`app/run_collector.py`). It prints the evidence, the data gaps and the timeline.
6. **Wrote 75 automatic tests** with pytest. They all pass.
7. **Set up a virtual environment** (`.venv`) and installed pytest into it (listed in `requirements.txt`).
8. **Small changes** so the tests use their own temporary database:
   - `get_connection()` can now take a database path
   - the loader's work moved into a reusable function, `load_all_cases()`

**What the collector finds in our 8 cases:** every flagged debit is linked to a real log, **except TXN-0606** in A-1006, which shows `data not available`. Some fields are empty because they don't apply (A-1005's ATM row has no IP or counterparty account, and A-1007's USD row has no balance). These are also listed as gaps, so nothing is silently guessed.

### Step 5 (2026-12-01): model call, prompt builder and report generator
1. **Wrote the model file** (`app/model_client.py`). This is the **only** file that talks to a model.
   - `generate_text(prompt)` sends the prompt to Gemini over a plain web request and returns the reply text.
   - It reads its settings from `.env`, so the key is never in the code.
   - It uses temperature 0 (the most predictable answers) and Gemini's "reply in JSON" option.
   - Every problem becomes a plain message:

     | Problem | Message says |
     |---|---|
     | No `.env` / no key / no model name | which setting to add |
     | No internet | "Could not reach Gemini. Check your internet connection." |
     | Too slow | "did not answer within N seconds" |
     | Bad key (HTTP 400/401/403) | "Gemini rejected the API key" |
     | Wrong model name (404) | "Model '…' was not found" |
     | Rate limit (429) | "Rate limit reached … wait a minute" |
     | Gemini server problem (5xx) | "server problem, try again" |
     | Blocked, empty or cut-off reply | the reason |

     The key never appears in any message. `MODEL_PROVIDER=ollama` gives "planned but not built yet".
2. **Created the report template file** (`report_template/full_report_v1.json`). It holds the 8 sections (ID, title, who writes it, what to include), the risk ratings and the 5 fixed actions.
3. **Wrote the prompt** as plain text (`prompts/report_prompt.txt`). Its 9 rules include:
   - use ONLY the data provided
   - write "data not available" for gaps
   - every claim cites real source IDs
   - one fact per claim, copied exactly
   - **never state the cause of the fraud as a fact**
   - earlier alerts only in section 5
   - totals only within one currency and direction
   - don't decide what is suspicious
   - return JSON only

   It then gives the exact output format, the value shapes, the scope rules and the action list.
4. **Wrote the prompt builder** (`app/prompt_builder.py`). `build_prompt(case, timeline)` fills the `{{SLOTS}}` in the prompt text with the template sections, the action list, the case data (as JSON) and the timeline.
5. **Wrote the generator** (`app/generator.py`). `generate_report_claims(alert_id)` collects the case, builds the timeline and the prompt, calls the model and reads the reply as JSON. Its only repair is removing ``` code fences. If the reply still isn't valid JSON, it returns a clear error and **does not guess**. It does **not** check the claims yet.
6. **Saved every run** in `runs/<alert_id>/<date-time>/`:
   - `prompt.txt` holds exactly what was sent
   - `raw_reply.txt` holds exactly what came back
   - `claims.json` holds the parsed claims (only if parsing worked)
   - `meta.json` records when, which model, the prompt and template versions, and the result (`parsed`, `invalid_json` or `model_error`)
7. **Wrote a script to see it** (`app/run_generator.py`). It prints the claims grouped by section, followed by the suggestions.
8. **Wrote 29 new tests**, which use **fake model replies** (no internet, no cost). All **104 tests** pass.
9. **Added a `.env.example` template, a `.gitignore`, and 2 libraries:** `python-dotenv` and `requests`.
10. **Design update** (`docs/02-design.md` 2.6): the `suggestions` block for the risk rating and the action. Section 8 is built by code.

### How to set up the .env file (one time)
The `.env` file holds your **secret API key**. It stays only on your computer.
1. Get a free Gemini API key: sign in at **https://aistudio.google.com/apikey** with a Google account and click "Create API key". Copy it.
2. In PowerShell, in the project folder, make your own `.env` from the template and open it:
   ```powershell
   Copy-Item .env.example .env
   notepad .env
   ```
3. Replace `paste-your-key-here` with your key. Check that `GEMINI_MODEL` is a model name listed in Google AI Studio (e.g. `gemini-3.5-flash`; `gemini-2.5-flash` is no longer available to new accounts, as found in Phase 4). Optional: `GEMINI_FALLBACK_MODEL` (e.g. `gemini-3.5-flash-lite`) is tried once when the main model is busy or too slow. Save and close. **Put the key only in `.env`, never in `.env.example`.**
4. **Never** share `.env`, paste the key into code or chat, or send the file to anyone. If the key leaks, delete it in AI Studio and create a new one.

**Privacy note:** with Gemini, the case data in the prompt is sent to Google's servers. That is fine for our **dummy** data. With real bank data this would need approval, and the planned **Ollama** option (a model running on your own computer) would keep the data local.

### Step 6 (2026-12-01): tally checks and the retry loop (Loop A)
1. **Wrote the checks** in `checks/report_checks.py`. They are plain Python, never call a model, and keep one function per check. Each returns a list of errors like:
   `{"check": "numbers_match", "claim_id": "C6", "message": "C6: Total wrong: report says 59,499.00 INR, actual 49,499.00 INR (sources TXN-0105, TXN-0106, TXN-0107, TXN-0108)."}`

   | # | Check | What it confirms |
   |---|---|---|
   | 0 | `format` | The JSON has the right shape: required fields, a valid type, unique claim IDs, and a scope on counts and amounts. Broken claims are reported here and skipped by the rest. |
   | 1 | `source_exists` | Every source ID exists in the database. |
   | 2 | `numbers_match` | Re-runs each count/amount `scope` on the data. The source IDs must be exactly that set, the count and total are recalculated, the currency matches, and the number in the text equals the value. |
   | 3 | `dates_times_match` | The time in the claim equals its source record's time, and the text shows the same date and time. |
   | 4 | `timeline_order` | Timeline claims are earliest first. |
   | 5 | `same_case_only` | Every source belongs to this alert and customer. Earlier alerts are allowed only in section 5. |
   | 6 | `names_ids_match` | Names, accounts, IDs and event types match character by character, and no text mentions another customer's name or account. |
   | 7 | `sections_complete` | Sections 1–6 are present, in order and not empty, and the `suggestions` block is valid (a rating and action from the fixed lists). |
   | 8 | `data_not_available` | "data not available" is used only where the collector found a gap, and no transaction is linked to a login the collector couldn't match. |

   `run_all_checks(report, case_data, db_path)` runs them all and returns every error together.
2. **Wrote the fix prompt** (`prompts/fix_prompt.txt`). It contains:
   - the exact errors
   - the previous report
   - "fix ONLY the failing claims, keep the rest, never guess, remove a claim rather than invent"
   - the full original instructions and data
3. **Wrote the loop** (`app/loop.py`). `run_report_loop(alert_id)` drafts, checks, and sends the errors back to fix, up to **3 attempts**.
   - **No errors:** status `passed`, and the report is saved as a `draft` for the analyst.
   - **Errors after attempt 3:** status `needs_manual_attention`, and the failed checks are kept.
   - **Model or connection error** (bad key, no internet, rate limit): it stops straight away with status `error`, because retrying won't help.
   - **Reply that isn't JSON:** counts as a failed attempt and is retried.
4. **Logged every attempt** as it happens:
   - one row in `loop_runs`: attempt number, checks passed/failed, the exact errors, model, prompt version, result, times and `duration_seconds`
   - its files in `runs/<alert>/<time>/attempt_N/`: the prompt, the raw reply, the claims and `checks.json`
   - one row per loop in `reports`, which moves from `generating` to `draft`, `needs_manual_attention` or `error`
5. **Wrote a fake model** (`app/fake_model.py`). It is **not AI**: it builds a correct report from the case data with fixed rules. Tests and `--offline` demos use it. Its report passes all checks for all 8 cases, which shows the checks don't fail correct reports.
6. **Wrote `app/run_loop.py`**. It prints every attempt, its errors and the final status, and has two options:
   - `--tamper` changes one number on purpose after attempt 1
   - `--offline` uses the fake model
7. **Wrote 41 new tests** (`tests/test_checks.py`, `tests/test_loop.py`). All **145 tests** pass.
8. **Small changes elsewhere:**
   - `generator.py`: the "call the model and parse" part is now a reusable function, `call_model_and_parse()`
   - `loop_runs`: new `duration_seconds` column
   - prompt v2: scope keys listed per table
   - `pytest.ini`: also looks in `checks/`

### Step 7 (2026-12-01): web screens, report renderer and analyst feedback (Loop B)
1. **Login with roles.** There are three demo users, kept in a new `users` table. Passwords are stored only as a **hash**, a one-way fingerprint made with `werkzeug.security`. Every page except login sends you to the login page if you aren't logged in.

   | Username | Password (demo only) | Role | Can do |
   |---|---|---|---|
   | `analyst1` | `demo-analyst-1` | Analyst | View, generate, edit, re-check, reject, approve, file |
   | `compliance1` | `demo-compliance-1` | Compliance head | View only (metrics come in Step 8) |
   | `admin1` | `demo-admin-1` | Admin | View only |

2. **Alert intake page (`/`).** It lists all alerts with each one's latest report and status. **Generate report** runs `run_report_loop` (Step 6), then shows **PASSED (draft)**, **NEEDS MANUAL ATTENTION** or **ERROR** and opens the review screen.
3. **Review screen (`/review/<report_id>`):**
   - **Left:** the draft, section by section. Every statement shows its source IDs as small clickable "chips".
   - **Right:** the evidence for **this alert only**: alert, customer, KYC, transactions, logs, earlier alerts, data gaps and timeline. Clicking a chip shows that original record and highlights its row.
   - A red **warning box** lists the failed checks when the status is "needs manual attention".
   - A **DRAFT - NOT APPROVED** mark stays until approval.
4. **Actions** (analyst only):

   | Action | What it needs | What it does |
   |---|---|---|
   | **Edit** (one section at a time) | A category and a reason | Saves the new text and adds a feedback row. The section then shows: *"This is the analyst's own text and is not re-checked by the tally checks."* |
   | **Re-run checks on my edits** | — | Checks every figure, date, time, ID and name in the edited text against this case's data. |
   | **Reject** | A reason (required) and a category | Sets the status to `rejected` and saves a feedback row. |
   | **Approve** | The analyst's **own** risk rating and action. For a "needs manual attention" report, also the tick "I have checked the failed checks manually" | Sets `approved`, records who approved it and when. |
   | **File** | An approved report | Sets `filed`. |

   Approved and filed reports can no longer be edited.
5. **The report renderer** (`app/renderer.py`):
   - It turns the checked claims into one statement per line, each ending with its source IDs, e.g. `… 20,000.00 INR was debited via UPI to Kiran Traders. [TXN-0105]`.
   - It builds section 8 (evidence references) from all cited IDs.
   - It marks the model's risk rating and action as *"model suggestion - the analyst decides"*.
   - The **layout** lives in its own file, `report_template/report_full_v1.html`, so the look can change without touching code.
6. **The audit log** (`app/audit.py`, new `audit_log` table) records who, what and when for every login (and failed login), logout, generation, edit, re-check, approval, rejection and filing.
7. **The feedback report** (`app/show_feedback.py`) lists recent feedback grouped by section, category, and section + category, then the recent changes with their before and after text. It **only reports**, and never changes a template or prompt.
8. **Basic web safety:**
   - every form carries a hidden secret token, which stops other websites submitting forms as you (CSRF protection)
   - the login cookie is signed with `FLASK_SECRET_KEY` from `.env`
9. **Offline mode for the web app:** `MODEL_PROVIDER=offline` in `.env` makes **Generate report** use the fake model, so you can click through everything without a key.
10. **Tests:** 27 new (`tests/test_web.py`, `tests/test_renderer.py`). All **172 tests** pass. I also started the real server in offline mode and clicked through it with a script: login, generate, then a review page with 56 source-ID chips and the DRAFT mark. A form with a wrong token was refused.

### Step 8 (2026-12-01): metrics page and PDF/Word export
1. **Wrote the metrics** (`app/metrics.py`). `calculate_metrics()` reads only `loop_runs`, `reports` and `analyst_feedback`. Whenever there is nothing to divide by, the value is **"no data yet"**, never a made-up 0 or an estimate. Here is how each number is calculated, in simple words:

   | Metric | How it is calculated |
   |---|---|
   | **Reports checked** | Reports that have loop attempts. Reports where the model **could not be reached** (bad key, no internet) are counted separately and left out of every check number, because no check ever ran on them. |
   | **First-time failure rate** | Take each checked report's **first** attempt. Count the ones whose result was not "passed", then divide by the number of checked reports. *Example: 2 of 4 first drafts failed a check → 50%.* |
   | **Average tries per report** | Count all attempts of all checked reports, then divide by the number of checked reports. *Example: 1 + 2 + 3 + 1 = 7 attempts ÷ 4 reports = 1.75.* |
   | **Needs manual attention** | Checked reports whose **last** attempt ended as "needs_manual_attention", divided by checked reports. It comes from the loop log, so it stays correct even after an analyst later approves the report. |
   | **Which checks fail most** | For each of the 9 checks, count the attempts in which it found **at least one** error. Three errors from the same check in one attempt count once. Sorted from most to least. |
   | **Time from Generate to draft ready** | For each checked report: the time the **last** attempt finished minus the time **Generate** was clicked (`reports.created_at`). Shown as the average, fastest and slowest. We don't use "alert raised", because the dummy alerts were raised days earlier. |
   | **Analyst edit rate** | Reports that reached an analyst (any status except "generating" and "error"). Count those with **at least one section edit**, then divide by that total. Rejections are not edits. Shown with a count of edits per section, most edited first. |
   | **Approved vs rejected** | Of the reports that reached an analyst: approved (including filed), rejected, and still waiting for a decision. |

2. **Built the metrics page** (`/metrics`, `app/templates/metrics.html`). It is **for the compliance head and admin only**: the analyst gets "403", and anyone not logged in goes to the login page. Each number has a one-line plain-English explanation, and the "which checks fail", "sections edited most" and "approved vs rejected" numbers have simple bar charts made with CSS. Opening the page is audit-logged (`view_metrics`).
3. **Wrote the exporter** (`app/exporter.py`). `export_report(report_id, "pdf"/"docx", "full"/"short")`:
   - builds the PDF with **reportlab** and the Word file with **python-docx**, both from the same content and in the template's section order
   - includes the alert ID, report ID and version, customer and account, generation time, export time and user, status, every statement with its **[source IDs]**, and the "analyst's own text, not re-checked" note on edited sections
   - **if not approved:** puts **"DRAFT - NOT APPROVED"** on **every page**. In the PDF it's a red banner at the top of each page plus a light diagonal "DRAFT" watermark; in Word it's in the page header, which repeats on every page. The file name ends in `_DRAFT`.
   - **if approved or filed:** no DRAFT mark, plus *"Approved by Demo Analyst One (analyst1) on <time>"* and the analyst's own risk rating and action
4. **The 2-page note** (`app/short_note.py`, rules in `report_template/short_note_v1.json`). It is built **by code, with no model call**, from the full report's current text. It only **picks** lines that are already in the full report:

   | Section | Rule |
   |---|---|
   | Case summary | Everything |
   | Profile / KYC | First 4 lines |
   | Timeline | Lines about a flagged transaction, a key account event (password change, new payee, limit change …) or a failed attempt. Max 10, then "(N more line(s) in the full report.)" |
   | Device / IP / location | Lines about a failed attempt, "data not available", or a device other than the first one seen in the case's logs. Max 6 |
   | AML / earlier alerts | First 4 lines |
   | Findings | First 3 lines, plus the suggested-rating line |
   | Recommended action | Everything |
   | Evidence references | One line: the source IDs the note uses |

   Sections the analyst edited are kept in full. A test checks that the note fits on **2 pages for all 8 cases**.
5. **Added export links** to the review screen, for every logged-in role. **Every export is audit-logged** (`export_report`: who, which report, format, kind and file name).
6. **Tests:** 22 new (`tests/test_metrics.py`, `tests/test_exporter.py`), and **194 pass** in total. The metrics test uses 5 hand-made reports whose right answers were worked out by hand.
7. **Libraries:** added `reportlab`, `python-docx`, and `pypdf` (tests only, to read PDFs back). Updated `requests` to 2.34.2 to match the newer helper libraries these brought in.

### Step 9 (2026-12-01): ChromaDB for guidelines and past reports
**What ChromaDB is used for here, and what it is NOT used for**

ChromaDB is a **vector database**: it stores pieces of text in a way that lets you find them **by meaning**, not just by exact words. Ask "when must a case be reported" and it finds the paragraph about "a case is reportable when…", even though the words differ.

| ChromaDB **is** used for | ChromaDB is **NOT** used for |
|---|---|
| Finding the right paragraphs from our **fake guidelines** (GL-01…GL-04) and **fake past reports** (PR-01…PR-03) | Any **case data**: transactions, KYC/AML, devices, logs, customers, alerts. These **always** come from SQL (`collector.py`). |
| Helping the model with **wording, structure and reporting rules** | Being the **source of any fact** in a report. |
| Showing the **style** of earlier reports | Copying names, amounts or facts from past reports. A check stops this. |

**Example (A-1003, account takeover):**
1. For the case, the app asks ChromaDB 4 fixed questions plus *"account_takeover: Password reset and email change from a new device, then 3 NEFT debits to new payees at night"*.
2. It finds, among others, **GL-02 chunk 2** (distance 0.22): *"Include account events that explain the money movements: logins from new devices…, password or email changes, new payees…"*.
3. That paragraph goes into the prompt's **GUIDANCE** part, labelled "wording, structure and reporting rules ONLY - NOT evidence".
4. The model writes: *"On 2026-11-27 at 02:03: password_reset on device DEV-0302 in Jaipur."* with **`source_ids: ["LOG-0303"]`**, the real log record from SQL. It may add `guidance_ids: ["GL-02"]` to show which guideline shaped the wording.
5. Had the model written `source_ids: ["GL-02"]` (a guideline as the "source" of a case fact), the **`guidance_use`** check would fail it. Had it copied "37,250.00" from past report PR-01, the **`past_report_copy`** check would fail it.

**What we did:**
1. **Wrote 7 clearly fake documents** in `data/knowledge/`. Each starts with a small header (`ID`, `Type`, `Title`, `Names`) and says it is fictional.
   - The **guidelines** cover: when a case is reportable (GL-01), describing a timeline (GL-02), wording findings without stating the cause (GL-03), and what each section must contain (GL-04).
   - The **past reports** (PR-01…PR-03) use made-up names and figures that appear in none of our 8 cases.
2. **Wrote `app/vector_store.py`.** It holds **all** ChromaDB code:
   - `ingest_documents()` splits each document into paragraph-sized chunks (35 in total) and stores them with `doc_id`, `chunk_no`, `doc_type` and `title`. It starts fresh each time, so there are no duplicates.
   - `search_guidance(query, n=3)` returns the closest chunks with their document IDs. It **returns nothing** if no chunk is closer than the limit, and it never makes up text.
   - `guidance_for_case(case)` collects at most 6 chunks for a case. If the store is missing or broken, it returns "unavailable", and the report is still generated without guidance.
   - The **embedding function** (the piece that turns text into numbers) can be swapped: `local` (ChromaDB's built-in all-MiniLM-L6-v2 model, which runs on your computer) or `fake` (word overlap, for tests).
   - **Telemetry is switched off**, so ChromaDB sends no usage data anywhere.
3. **Chose the "close enough" limit by measuring.** With the local model, good matches scored 0.29–0.56 and unrelated questions ("best pizza in town", "football world cup results") scored 0.80 or more. The limit is **0.60** (`MAX_DISTANCE` in `vector_store.py`).
4. **Wrote two scripts:** `app/ingest_knowledge.py` builds the store, and `app/search_guidance_demo.py "question"` prints the matches and their distances.
5. **Prompt v3:**
   - a new **GUIDANCE** part listing each chunk with `[doc ID | type | title | chunk]`
   - new rules 10–12: guidance is only for wording, never in `source_ids`; past reports are style only, never copy from them
   - an optional `guidance_ids` field on claims
   - each run saves which guidance it used (`guidance.json`, and `meta.json` for the generator)
6. **Two new checks** in `checks/report_checks.py`:
   - `guidance_use`: fails any claim with a GL/PR ID in `source_ids` (and says "as its ONLY source" when there's no real record), and any unknown ID in `guidance_ids`
   - `past_report_copy`: fails any claim containing a name from a past report's header, or a figure (100 or more, or with decimals) that appears in a past report but **not** in this case's data. Dates, times and IDs are removed before figures are compared.

   The other 9 checks still compare case claims against case records only. There are now **11 checks**.
7. **Section 8 (evidence references)** now ends with *"Guidance referred to (wording and structure only, not evidence): GL-02"* when the model listed any.
8. **Tests:** 19 new (`tests/test_vector_store.py`, `tests/test_guidance_checks.py`), all with fake offline embeddings. All **213 tests** pass. Every test uses an empty, temporary store location, so your real `data/chroma/` is never touched.
9. **Small changes:**
   - the shared helpers for finding figures and dates moved into `report_checks.py`, so the edit check and the copy check use the same code
   - the empty root `knowledge/` folder was removed (documents now live in `data/knowledge/`)
   - `chromadb==0.6.3` and a matching `posthog==5.4.0` were added. A newer posthog made ChromaDB print a harmless telemetry error even with telemetry off.

### Step 8A (2026-12-08): case page, safer Generate button, search, role links, "filed" rule
**First, a check against the design** (nothing changed in this part). Result:
- **Review screen, already there:** DRAFT banner, failed-checks box, clickable source IDs, Edit with the "analyst's own text" notice, Re-run checks, Approve, Reject (reason required), the category list, and PDF / Word / 2-page note export.
- **Partly there:**
  - The APPROVED line is only in the report footer, not a banner at the top.
  - "Back to Alerts" is only in the top bar.
  - The feedback summary is only on the Metrics page and in `show_feedback.py`.
- **Missing:** a panel listing every loop attempt, and an audit log page.

Only the items below were then built, after the user's OK.

1. **Clickable alert ID → case page** (`/alerts/<alert_id>`, new `case.html`).
   - A read-only page with the alert, the customer, KYC/AML, the flagged transactions and the timeline.
   - Everything comes from `collect_case()` for **that one alert**, so nothing from another customer can appear (tested with the look-alikes Rohan Mehra and Rohan Mehta).
   - It has a Generate button (analysts only) and "Back to Alerts" links. Opening it generates nothing.
2. **Safer "Generate report"** (`_generate.html`, `static/generate.js`, `web.py`, `loop.py`).
   - **In the browser:** the button is disabled at once, and "Generating... this can take a while (up to 3 tries)" appears.
   - **On the server:** while a run for an alert is going on, a second Generate for the same alert is refused with "already being generated" (HTTP 409) and audit-logged.
     - The server keeps a list of alerts being generated, protected by a lock (`threading.Lock`).
     - It also checks for any report still marked `generating`.
     - So even a double click or a second tab cannot make two reports at once.
   - **When a run fails:** if the model can't be reached, or gives no readable reply in any of the 3 tries, the analyst sees a clear message and the button works again. **No empty report is kept.**
     - The attempts stay in `loop_runs` (with an empty `report_id`), in `runs/` and in the audit log.
     - The Metrics page counts these runs as "got no usable answer from the model".
     - This replaces the earlier behaviour (an "error" report, or "needs manual attention" with no draft). The 2 old error reports, RPT-0029 and RPT-0030, were left as they are.
3. **"A draft already exists" question.**
   - If the alert already has a report in `draft` or `in_review`, clicking Generate first asks "A draft already exists for this alert. Generate a new one?", with **Cancel** and **Generate**. It's a plain HTML `<dialog>`.
   - Old drafts are kept, newest first.
4. **Search and filters on the Alerts page.**
   - A search box (alert ID or customer name, any letter case), plus Alert status and Fraud type lists.
   - They work through the address bar, for example `/?q=rohan&type=account_takeover`, so a filtered list can be bookmarked.
   - "Showing X of Y alerts", and "No alerts match" when nothing fits. No new libraries.
5. **Links by role, and a new audit log page.**
   - **Metrics** is shown to the compliance head and admin; **Audit log** (new page `/audit`, the latest 300 entries, newest first) only to admin.
   - Analysts see neither link. The **server** also refuses the wrong role (403), so typing the address doesn't help.
6. **Filed alerts.**
   - **The finding:** A-0901 and A-0902 said "filed" but had no approved report.
   - **What they are:** the **earlier alerts** of Rohan Mehta (A-1003) and Arjun Pillai (A-1005). They are only there so report section 5 has an earlier alert to mention, and they were meant as cases closed **before** this app existed.
   - **The fix (the user agreed):** both are now **`closed`**, in `data/cases/A-1003.json`, `data/cases/A-1005.json` and the live database. The database was backed up first (`data/backups/fraud_poc_before_step8a_2026-12-08.db`), and the change is in the audit log.
   - **The new rule:** two **database triggers** (`db_setup.py`) refuse to make an alert `filed` unless it has an approved report. This holds for every page, script or typed SQL, not only the File button.
   - The File action now changes the report and the alert **together** (both or neither), and shows the reason if the database refuses.
7. **Tests:**
   - 21 new tests in `tests/test_step8a.py`.
   - 2 earlier tests updated on purpose to the new "no empty report" rule: `test_loop.py::test_model_error_stops_immediately` and `test_failure_behaviour.py::G-3`.
   - **All 342 tests pass.**

### Step 8B (2026-12-11): reports only for open alerts (open item O-12)
- **The problem:** Rohan Mehta's reports RPT-0036 and RPT-0037 said "needs manual attention" with empty sections.
  - They were made for **A-0901**, his earlier alert from June 2026, which is closed (the customer confirmed the transfer was genuine).
  - The app holds **no evidence** for A-0901 (0 transactions, 0 KYC/AML, 0 device logs). A-0901 is only there as history for his real case, A-1003.
  - With nothing to report, the sections stayed empty, `sections_complete` failed 3 times, and the report was flagged. The app was right **not** to invent anything.
- **The fix (the user agreed):** a report can be generated only for an **open** alert.
  - For closed and filed alerts, the Generate button is gone. The Alerts page shows "No new reports (closed)", and the case page says "This alert is closed. Reports are made only for open alerts."
  - The **server** also refuses (409) and writes `generate_refused` to the audit log, so a hand-made request doesn't work either.
  - RPT-0036 and RPT-0037 were **kept** as they are (nothing deleted).
- **Tests:** 3 new tests in `tests/test_step8a.py`. **All 345 tests pass.** The running app was checked too: A-0901 and A-0902 show no button, while A-1001 to A-1008 still have one.

### Step 8C (2026-12-15): show the analyst WHY a report failed or was rejected
- **The problem:** the reasons were saved but hard to see.
  - A **rejected** report's reason appeared only in a small "Analyst changes" table at the bottom of the review page.
  - A **needs manual attention** report listed its failed checks by code name only (e.g. `sections_complete`).
  - On the **Alerts page**, every report showed only a status word, with no reason.
- **The fix (the user agreed):**
  1. **Review page, rejected:** a red box at the top: "REJECTED by analyst1 on <date and time>", the category, the reason, and "This report will never be filed."
  2. **Review page, needs manual attention:** each failed check now shows **plain words** first, e.g. "An amount, total or count is different from the real data.", then the code name and the exact error.
  3. **Alerts page:** one short red line under each report badge (long text is cut at 80 characters with "…"):
     - rejected → "Reason: Totals look off"
     - needs manual attention → "1 check failed: numbers don't match"
     - error → "Not generated: The free DAILY quota is used up."
  4. The plain words live in a new file, `checks/check_explanations.py`, next to the checks.
- **Nothing else changed:** not the checks, the AI, the database tables (the reasons were already saved) or who can reject.
- **Tests:** 7 new tests in `tests/test_step8c.py`. **All 352 tests pass.**

### How "suspicious" is decided
The app does **not** decide which transactions are suspicious. The bank's fraud system (in our dummy world, `DummyFraudEngine`) marks the transactions it included in the alert with `flagged_by_alert = 1`. Our app only reads that mark.

### What the expected-facts files contain
| Field | Meaning |
|---|---|
| `customer_id`, `customer_name`, `account_number` | The exact identity values the report must use |
| `suspicious_txn_count`, `suspicious_txn_ids` | How many transactions are flagged, and which ones |
| `suspicious_totals` | Totals of flagged transactions, **one line per currency and direction** (so INR and USD, or credits and debits, are never mixed) |
| `first_suspicious_txn_time`, `last_suspicious_txn_time` | The time window of the flagged transactions |
| `first_event_time`, `last_event_time` | Earliest and latest time across **all** transactions and logs of the case |
| `device_ids` | Every device that appears in the case's logs |
| `earlier_alert_ids` | Earlier alerts for the same customer |
| `forbidden_ids` *(A-1003, A-1008)* | IDs from the look-alike case that must **never** appear in this report |
| `missing_data` *(A-1006)* | What is missing, which the report must admit rather than guess |
| `notes` | Traps and the wrong answers a careless report might give |

## 3. Why we did it this way
- **Case data in JSON files, not typed into the code:** JSON files are easy to read and change, and they keep data apart from code. You can open `data/cases/A-1001.json` and read the whole story.
- **The loader always starts from an empty database:** running it twice gives the same result, so there is no chance of half-old, half-new data.
- **`alert_id` and `customer_id` are added by the loader:** the case files stay short, and every row is still linked to its alert. That link is what makes "filter by alert ID" possible.
- **Clearly fake data:**
  - account numbers start with `9999`
  - emails end in `@example.com` (a domain reserved for examples)
  - IP addresses come from ranges reserved for documentation (`192.0.2.x`, `198.51.100.x`, `203.0.113.x`)
  - ID numbers are masked
  - addresses say "(dummy)"
- **Expected facts are written separately from the data:** they are the "answer key". Later, the build loop compares reports against them.
- **Totals split by currency and direction:** this is exactly the mistake broken case (b) tests, so the answer key must not make it either.
- **`?` placeholders in SQL:** values are passed separately from the SQL text. This is the safe way to put values into a query (it prevents "SQL injection").
- **No extra libraries:** `sqlite3` and `json` come with Python, so there is nothing to install yet.

*Step 4:*
- **Filter by both alert and customer, then double-check:** the look-alike case (A-1008) shows how easily data can get mixed up. Two independent guards are safer than one.
- **Return an error instead of crashing:** the web page we build later can show the message to the analyst.
- **The `"data not available"` text instead of an empty value:** an empty value can be silently skipped or filled in by the model. A visible marker forces the report to say what is missing.
- **Matching rules as constants at the top of the file:** the 60-minute window and the channel-to-event table are design choices, not facts. Keeping them in one visible place makes them easy to review and change.
- **The timeline sorted by (time, ID):** sorting by time alone can put tied events in any order. Adding the ID makes the result identical on every run, which the checks and tests depend on.
- **Normal transactions in a separate list:** the counts and totals only ever use the flagged list, while the report can still describe "what is usual for this customer".
- **Tests on a temporary database:** tests must never change your real data, and every test run starts from the same known state.
- **Virtual environment:** project libraries (like pytest) stay inside this project and don't affect other Python work on your computer.

*Step 5:*
- **One model file:** swapping Gemini for Ollama (or anything else) means changing one file, and the rest of the app never notices.
- **Plain web requests instead of Google's SDK:** you can see exactly what is sent and received, error codes like 429 are easy to explain, and Ollama works the same way.
- **The key in `.env`, not in code:** code gets copied and shared, and a key in code leaks with it. `.gitignore` also keeps `.env` out of Git.
- **Prompt and template in their own files:** the feedback loop will improve them often. Plain text files can be edited without touching code, and `PROMPT_VERSION` records which version made each run.
- **Temperature 0 plus "reply in JSON":** the most predictable, machine-readable answers.
- **Only one repair (removing code fences):** models often wrap JSON in ``` marks, and removing them changes nothing in the content. Any other "fixing" would be guessing.
- **Saving the prompt and raw reply of every run:** if a report is ever questioned, we can show exactly what the model was given and what it said. This is an audit trail.
- **"Don't state the cause":** only a human investigator can conclude *why* something happened. The model reports what the evidence shows.
- **Fake model in tests:** real calls cost quota, need internet and give slightly different answers. Fake replies make tests free, fast and repeatable, and let us test rare problems like rate limits on demand.

*Step 6:*
- **Checks in plain code, not the model:** a model checking its own work can make the same mistake twice. Code gives the same answer every time and can be tested.
- **Checks in their own folder (`checks/`):** they are the safety net, so they should be easy to find, review and change without touching the app. One line in `loop.py` tells Python where to find them.
- **Exact error messages:** "Total wrong: report says 59,499.00, actual 49,499.00 (sources …)" tells the model, and later the analyst, exactly what to fix. "Something is wrong" would not.
- **Re-running the `scope`:** without it, the model could leave out a transaction and the total of the IDs it *did* list would still add up.
- **Checking the text as well as the value:** the analyst reads the text, not the value. A sentence saying 50,000 while the value says 49,499 is a real error.
- **Max 3 attempts, then a human:** more tries cost time and money and rarely help. A clear "needs manual attention" is safer than a forced pass.
- **Stopping at once on model errors:** a bad key or no internet won't fix itself in 3 retries.
- **The full report sent back each time:** merging partial fixes is error-prone. The model returns the whole report, and every check runs again on all of it, so a fix can't silently break something else.
- **Logging as it happens:** if the program stops halfway, the attempts so far are still recorded.
- **The fake model's report passes every check:** this proves the checks don't wrongly fail good reports. The tests also break that report on purpose to prove the checks catch real mistakes.

*Step 7:*
- **Only the analyst role can change a report, and only by clicking:** the rule is "the AI never approves". The loop can only produce `draft` or `needs_manual_attention`. `approved` is set in exactly one place: the Approve button, which needs a logged-in analyst.
- **The analyst picks their own risk rating and action:** the model's values are shown as suggestions only, and approval is refused until the analyst chooses.
- **Section-by-section text with `[IDs]` on each line:** the analyst edits normal text but can still keep (and see) the sources. The same text drives the screen today and the export in Step 8.
- **Edits are labelled "not re-checked":** a human's text isn't structured claims, so the full checks can't run on it. The text check is a helpful second look, not a guarantee, and the notice makes that honest.
- **A reason and a category on every change:** without them, feedback is just noise. With them, `show_feedback.py` can show patterns like "the timeline is often corrected for wrong figures".
- **Feedback is reported, not applied:** a person decides what to change in the prompt, template or checks. The model is never trained on it.
- **Evidence from the report's own alert only:** the review page calls `collect_case()` for that alert, so another alert's data can't appear.
- **Hashed passwords, form tokens, a signed cookie:** these are basic web safety habits worth learning even in a local PoC.

*Step 8:*
- **"No data yet" instead of 0:** "0% failures" and "nothing measured yet" mean very different things. Showing 0 when nothing was measured would be inventing a number.
- **Model-error runs kept out of the check numbers:** a missing API key says nothing about report quality and shouldn't make the checks look better or worse.
- **Loop outcomes read from `loop_runs`, decisions from `reports`:** the loop log never changes later, so "needs manual attention" stays true even after a human approves the report.
- **Metrics for the compliance head and admin only:** they oversee quality. Analysts focus on cases.
- **One content builder, two file formats:** PDF and Word always say the same thing, and only the drawing differs.
- **DRAFT on every page, not just the first:** pages of a printed draft can get separated, so each one has to say it isn't approved.
- **The note picks lines and writes nothing new:** a second model run would create new, unchecked text. Picking already-checked lines keeps the note as trustworthy as the full report.
- **Any logged-in role may export, and every export is audited:** they can all read the report anyway. The audit log shows who took a copy, and the DRAFT mark keeps drafts from passing as final.
- **CSS bars instead of a chart library:** nothing to download, it works offline, and it's easy to read and change.

*Step 9:*
- **Case facts only from SQL:** case data in a "search by meaning" store could return a *similar* customer's record. That's exactly the look-alike problem of A-1008. SQL filtered by alert ID returns exactly this case and nothing else.
- **All ChromaDB code in one file:** swapping to another vector database later means changing `vector_store.py` only.
- **Local embeddings and telemetry off:** the documents never leave your computer and nothing is reported to anyone. With real bank guidelines, that matters.
- **A distance limit instead of "always return the top 3":** if nothing is relevant, returning the "least bad" paragraphs would push unrelated text into the prompt. Returning nothing is honest.
- **Guidance is optional:** if the store is missing, reports are still generated and checked. Guidance improves wording but never decides facts.
- **`guidance_ids` separate from `source_ids`:** the model can say which guideline it followed without that guideline ever counting as evidence.
- **The copy check ignores small numbers and strips dates, times and IDs:** "3 transfers" or "2026-11-28" appear everywhere, and treating them as copied would raise false alarms. Amounts, account numbers and names are what a careless copy would leak.
- **Fake embeddings in tests:** no 80 MB download, no network, and the same result every time.

*Step 8A:*
- **Case page uses `collect_case()`:** the same function as the review screen, so the "only this alert's data" rule is enforced in one place, not copied.
- **Double clicks are stopped on the server, not only by the button:** a disabled button only helps someone who has JavaScript working. The server lock also stops a second tab, a refresh or a script.
- **No empty report after a failed run:** a report with nothing in it only clutters the list and looks like work. The evidence of what went wrong is still kept (attempts, run files, audit log).
- **Filters in the address bar (query string):** this needs no JavaScript library, is easy to test, and a filtered list can be bookmarked or shared.
- **The "filed" rule lives in the database (triggers):** a rule in one page can be forgotten by the next page or script. A rule in the database can't be skipped.
- **"closed" for the earlier alerts, instead of "open" or a made-up approved report:** "open" would invite new reports on old cases, and adding approvals that never happened would be inventing data.

*Step 8B:*
- **Only open alerts get reports:** a closed or filed alert is finished work. An earlier alert has no evidence of its own, so any report for it would be empty or invented.
- **Checked on the server, not only by hiding the button:** the same reason as Step 8A. A hidden button doesn't stop a typed address or a script.
- **One list of allowed statuses (`GENERATE_ALERT_STATUSES`):** the pages and the server read the same list, so they can't disagree.

*Step 8C:*
- **The reason is shown where the analyst already looks:** on the Alerts page next to the status, and at the top of the review page. The analyst shouldn't have to scroll to a table to find out why.
- **Plain words AND the code name:** analysts read the plain words, and whoever maintains the checks still sees the exact check name and error.
- **Plain words kept in `checks/`:** the wording sits next to the checks it explains, so both are improved together (the CLAUDE.md rule: checks stay apart from `app/`).
- **No new database columns:** the reason was already saved (`reports.decision_reason`, `analyst_feedback`, `loop_runs.errors_json`). We only show it.

## 4. Files created or changed
| File | What it does |
|---|---|
| `app/db_setup.py` | Creates `data/fraud_poc.db` and the 8 tables. `--reset` deletes everything first. Other scripts reuse its `get_connection()` and `create_tables()`. |
| `app/load_dummy_data.py` | Wipes the database, loads every case file from `data/cases/`, and prints the row counts. It stops and saves nothing if an ID is duplicated. |
| `app/view_case.py` | `python app/view_case.py A-1001` prints one case: the alert, customer, KYC/AML, earlier alerts, transactions (flagged ones marked `*`) and logs. |
| `data/cases/A-1001.json` … `A-1008.json` | The 8 dummy cases (plus the 2 earlier alerts inside A-1003 and A-1005). |
| `data/expected/A-1001.json` … `A-1008.json` | The correct answers for each case. |
| `data/fraud_poc.db` | The SQLite database. It is **created by the scripts**, not edited by hand, and you can delete it and rebuild it at any time. |
| `docs/02-design.md` | Updated: `A-1001` ID format, ID rules, and the new `flagged_by_alert` column. |
| `docs/03-development.md` | This file. |
| `docs/00-progress-log.md` | New entries for Step 3 and Step 4. |
| *Step 4:* | |
| `app/collector.py` | `collect_case(alert_id)`: gets all evidence for one alert, keeps IDs, marks gaps, and never mixes in other cases. |
| `app/timeline.py` | `build_timeline(case)`: one time-ordered list of all transactions and log events. |
| `app/run_collector.py` | Prints the collector's result and the timeline for one alert. |
| `tests/conftest.py` | Shared test setup. Builds a temporary database with the 8 cases and reads the expected files. |
| `tests/test_collector.py` | Tests for the collector: counts, totals, identity, look-alike leaks, missing data, errors. |
| `tests/test_timeline.py` | Tests for the timeline: time order, first/last time, nothing missing, same order every time. |
| `pytest.ini` | Settings for pytest: code lives in `app/`, tests live in `tests/`. |
| `requirements.txt` | Outside libraries the project needs (only `pytest` so far). |
| `.venv/` | The virtual environment (created by a command, not edited by hand). |
| `app/db_setup.py` | Changed: `get_connection()` can take a database path (used by tests). |
| `app/load_dummy_data.py` | Changed: the loading work is now in a reusable `load_all_cases()` function. |
| *Step 5:* | |
| `app/model_client.py` | The only file that calls a model. `generate_text(prompt)` returns the reply or raises a plain-English `ModelError`. |
| `app/prompt_builder.py` | `build_prompt(case, timeline)` fills the prompt text with the template and the case data. |
| `app/generator.py` | `generate_report_claims(alert_id)`: collect, build the prompt, call the model, parse the JSON, save the run. No checking yet. |
| `app/run_generator.py` | Prints the drafted claims for one alert, grouped by section. |
| `prompts/report_prompt.txt` | The instructions and rules sent to the model (prompt version v1). |
| `report_template/full_report_v1.json` | The report template: 8 sections, risk ratings, the 5 fixed actions. |
| `.env.example` | A template for `.env` (no real key). |
| `.env` | **Your** settings and secret key. You create it, and it must never be shared. |
| `.gitignore` | Tells Git never to save `.env`, `.venv`, the database or `runs/`. |
| `runs/` | Created automatically. One folder per model run, holding the prompt, raw reply, claims and meta. |
| `tests/test_generator.py` | Generator tests with fake replies: valid, fenced, invalid, empty, model error, unknown alert, saved files. |
| `tests/test_prompt_builder.py` | Checks the prompt holds the case data, the rules, all sections, the data gaps, and no look-alike data. |
| `tests/test_model_client.py` | Checks each model problem gives a plain message (fake internet answers) and the key is never shown. |
| `requirements.txt` | Added `python-dotenv` and `requests`. |
| `docs/02-design.md` | Section 2.6: the `suggestions` block. Section 7 is given as a suggestion and section 8 is built by code. |
| *Step 6:* | |
| `checks/report_checks.py` | The 9 checks (plain Python) and `run_all_checks()`. |
| `prompts/fix_prompt.txt` | The "please fix these exact errors" prompt (version fix-v1). |
| `app/loop.py` | `run_report_loop(alert_id)`: draft → check → fix, max 3 attempts. Logs every attempt and has the `tamper_one_number()` test helper. |
| `app/fake_model.py` | A pretend model (rules, not AI) for tests and `--offline` demos. |
| `app/run_loop.py` | Runs the loop for one alert and prints each attempt (`--tamper`, `--offline`). |
| `tests/test_checks.py` | At least one pass and one fail test for every check, plus the look-alike and missing-data cases. |
| `tests/test_loop.py` | Loop tests: fixed on try 2, never fixed (stops at 3), invalid JSON, model error, broken cases, `loop_runs` logging, saved files, tamper mode. |
| `app/generator.py` | Changed: `call_model_and_parse()` and `model_info()` can now be reused by the loop. |
| `app/prompt_builder.py` | Changed: `build_fix_prompt()` added; prompt version is now v2. |
| `prompts/report_prompt.txt` | Changed: allowed scope keys listed per table. |
| `app/db_setup.py` | Changed: `loop_runs.duration_seconds` added, and new report statuses noted. |
| `pytest.ini` | Changed: tests can import from `checks/` too. |
| `docs/02-design.md` | Step 6 notes: the extra checks, the new statuses, `duration_seconds`. |
| *Step 7:* | |
| `app/web.py` | The Flask app: login, alert intake, generate, review screen, and the edit/re-check/reject/approve/file actions. Start it with `python app/web.py`. |
| `app/users.py` | Demo users, password hashing, login check, role names. |
| `app/audit.py` | `write_audit()`: adds one who/what/when row to `audit_log`. |
| `app/renderer.py` | Claims → readable section text with `[IDs]`, plus section 8, plus HTML using the layout file. |
| `report_template/report_full_v1.html` | The report's layout (Jinja template), separate from the code. |
| `checks/edit_checks.py` | "Re-run checks on my edits": checks the figures, dates, times, IDs and names in edited text. |
| `app/show_feedback.py` | Lists recent analyst feedback grouped by section and category (report only). |
| `app/templates/base.html`, `login.html`, `alerts.html`, `review.html`, `error.html` | The web pages. |
| `app/static/style.css`, `app/static/review.js` | Styling, plus clickable source IDs and filling the section editor. |
| `tests/test_web.py` | Web tests: login redirect, audit, generate, failed checks shown, own alert only, edit feedback, reject reason, approve, roles, file, form token. |
| `tests/test_renderer.py` | Renderer, edit-check and feedback-summary tests. |
| `app/db_setup.py` | Changed: new tables `users` and `audit_log`, `reports.sections_json`, new feedback categories. |
| `app/load_dummy_data.py` | Changed: also creates the 3 demo users. |
| `requirements.txt` | Added `Flask==3.0.3`. |
| `.env.example` | Added `FLASK_SECRET_KEY`, and the `offline` option for `MODEL_PROVIDER`. |
| `docs/02-design.md` | Tables 9 (`users`) and 10 (`audit_log`), `sections_json`, the new feedback categories. |
| *Step 8:* | |
| `app/metrics.py` | `calculate_metrics()`: all metric numbers, or "no data yet". |
| `app/templates/metrics.html` | The metrics page: numbers, plain-English explanations, CSS bar charts. |
| `app/exporter.py` | `export_report()`: PDF (reportlab) and Word (python-docx), with the DRAFT mark until approval. |
| `app/short_note.py` | Builds the 2-page note by picking lines from the full report. |
| `report_template/short_note_v1.json` | The short-note rules (per-section limits, key event types). |
| `app/web.py` | Changed: `/metrics` (compliance head and admin) and `/review/<id>/export` (any role, audited). |
| `app/templates/base.html`, `review.html` | Changed: "Metrics" link for the allowed roles, export links on the review screen. |
| `app/static/style.css` | Changed: metrics layout and bars. |
| `tests/test_metrics.py` | Metrics from hand-made rows, "no data yet", and who may open the page. |
| `tests/test_exporter.py` | DRAFT mark on every page, approved without it, all sections in order, source IDs, the 2-page note, audit, errors. |
| `requirements.txt` | Added `reportlab`, `python-docx`, `pypdf`. `requests` updated to 2.34.2. |
| `docs/02-design.md` | The short note is now built by code (no model). New audit actions. |
| *Step 9:* | |
| `data/knowledge/GL-01.md` … `GL-04.md` | 4 fake guidelines (reportable cases, timelines, wording findings, section contents). |
| `data/knowledge/PR-01.md` … `PR-03.md` | 3 fake past reports, for style only, with made-up names and figures. |
| `app/vector_store.py` | **All** ChromaDB code: ingest, search with a distance limit, guidance for a case, and the swappable embeddings (local / fake). |
| `app/ingest_knowledge.py` | Builds the guidance store from `data/knowledge/` (`--fake` for no download). |
| `app/search_guidance_demo.py` | Prints matching chunks, document IDs and distances for a question. |
| `data/chroma/` | The ChromaDB store. Created by `ingest_knowledge.py`; not in Git. |
| `prompts/report_prompt.txt` | Changed (v3): rules 10–12, the `guidance_ids` field, the GUIDANCE part. |
| `app/prompt_builder.py` | Changed: `format_guidance()`; `build_prompt` / `build_fix_prompt` take guidance. |
| `app/generator.py`, `app/loop.py` | Changed: fetch guidance for the case and record which was used (`meta.json` / `guidance.json`). |
| `app/renderer.py` | Changed: section 8 lists the guidance used, labelled "not evidence". |
| `checks/report_checks.py` | Changed: checks `guidance_use` and `past_report_copy`; shared figure/date helpers; the knowledge-file reader. |
| `checks/edit_checks.py` | Changed: uses the shared helpers (no behaviour change). |
| `tests/test_vector_store.py`, `tests/test_guidance_checks.py` | New tests (fake embeddings). |
| `tests/conftest.py` | Changed: every test uses an empty, temporary guidance-store location. |
| `tests/test_loop.py` | Changed: run folders now also hold `guidance.json`. |
| `pytest.ini` | Changed: hides one harmless warning from inside chromadb. |
| `requirements.txt` | Added `chromadb==0.6.3`, `posthog==5.4.0`. |
| `.gitignore`, `.env.example` | `data/chroma/` ignored; `EMBEDDING_PROVIDER` setting. |
| `README.md`, `CLAUDE.md`, `docs/02-design.md` | Folder map and design updated (`data/knowledge/`, `data/chroma/`, `guidance_ids`, new checks). |

*Step 8A:*

| File | What it does |
|---|---|
| `app/templates/case.html` | **New.** The read-only case page for one alert, with Generate and Back to Alerts |
| `app/templates/audit.html` | **New.** The audit log page (admin only) |
| `app/templates/_generate.html` | **New.** The shared Generate button, the "draft already exists" question and the "Generating..." message |
| `app/static/generate.js` | **New.** Disables the button at once, asks the question, and re-enables the button when the page comes back |
| `app/web.py` | Changed: case page, search and filters, one-run-per-alert guard, `/audit` page, filing report and alert together |
| `app/loop.py` | Changed: a run with no readable report keeps no report row (`_discard_report_row`) |
| `app/metrics.py`, `app/templates/metrics.html` | Changed: counts runs that kept no report |
| `app/db_setup.py` | Changed: two triggers, "an alert can be filed only when it has an approved report" |
| `app/templates/alerts.html`, `app/templates/base.html`, `app/static/style.css` | Changed: alert ID link, search and filters, Audit log link for admin, dialog style |
| `app/run_loop.py` | Changed: prints "(none kept)" when a run keeps no report |
| `data/cases/A-1003.json`, `data/cases/A-1005.json` | Earlier alerts A-0901 / A-0902: `filed` → `closed` |
| `tests/test_step8a.py` | **New.** 21 tests for this step |
| `tests/test_loop.py`, `tests/test_failure_behaviour.py` | 2 tests updated to the "no empty report" rule |

*Step 8B:*

| File | What it does |
|---|---|
| `app/web.py` | Changed: `GENERATE_ALERT_STATUSES = ("open",)`; Generate refuses other alert statuses (409, audit log) |
| `app/templates/alerts.html` | Changed: no Generate button for closed or filed alerts ("No new reports") |
| `app/templates/case.html` | Changed: "This alert is closed. Reports are made only for open alerts." instead of the button |
| `tests/test_step8a.py` | 3 new tests (A-0901 and A-0902 closed, and an alert after it is filed) |

*Step 8C:*

| File | What it does |
|---|---|
| `checks/check_explanations.py` | **New.** Plain words for each of the 11 check names (plus "model" for AI problems) |
| `app/web.py` | Changed: works out a one-line reason for each report on the Alerts page; passes plain words and the rejection details to the review page |
| `app/templates/review.html` | Changed: red "REJECTED by … Reason: …" box; plain words for each failed check |
| `app/templates/alerts.html` | Changed: one red reason line under rejected, needs-attention and failed reports |
| `app/static/style.css` | Changed: style for the reason line (`.report-reason`) |
| `tests/test_step8c.py` | **New.** 7 tests for this step |

## 5. How the loop engineering is used in this phase
- **Report check loop:** nothing runs yet, but the material for it now exists. Every row has a source ID, every case row has an `alert_id`, and the expected-facts files hold the correct numbers, times, devices and names the checks will compare against.
- **Analyst feedback loop:** the `analyst_feedback` table exists and is empty. It fills up once analysts review reports.
- **Build loop:** the 3 broken cases are deliberate tests.
  - **A-1006** should make a careless report fail the "source exists" and "dates and times" checks, because it invents a missing login or KYC date.
  - **A-1007** should make it fail "numbers match", because it mixes currencies, rounds paise or ignores the reversal.
  - **A-1008** should make it fail "same case only" and "names and IDs match", because it borrows A-1003's data or name.

  Later we will measure: was every broken case caught?

*Step 4:*
- **Report check loop:** the collector's output is the "original data" the checks will compare claims against. Every record has its source ID, only this case's rows are present, and `data_gaps` tells the checks what may *not* be claimed. For example, a claim that TXN-0606 came from device DEV-0602 must fail, because its matching log is "data not available". The timeline's fixed order is what the "timeline order" check will compare against.
- **Build loop:** the 75 tests run the collector and timeline on all 8 dummy cases, including the 3 broken ones, and compare them with the answer keys. Re-run them after every change to know straight away if something broke.

*Step 5:*
- **Report check loop:** the model now returns claims in the exact format the checks (Step 6) will read: types, values, source IDs, scope. When the reply isn't valid JSON, the generator returns a clear error instead of guessing. In Step 6 that error will be one of the messages sent back to the model for a retry.
- **Analyst feedback loop:** the prompt (`prompts/report_prompt.txt`) and the template (`report_template/full_report_v1.json`) are separate, versioned files. They are exactly what analyst feedback will improve, and each run records which versions it used.
- **Build loop:** every run's prompt, raw reply and result are saved in `runs/`, so we can compare runs and measure how often the model gets the format right. Fake-model tests keep the code itself tested for free.

*Step 6: the report check loop (Loop A) is now built.*

**In simple words:** the model writes the report as a list of small facts, each with the IDs of the records it came from. Plain Python code (not the model) then tallies every fact against the database, the way an auditor ticks each line against the receipts. If anything doesn't tally, the code writes down exactly what is wrong and hands it back to the model: "fix these, keep the rest". This repeats at most 3 times. If it still doesn't tally, the report is marked **needs manual attention** and a human looks at it. The code never "fixes" anything itself, and it never lets a report through just because the tries ran out.

**Worked example: case A-1001 with a deliberate mistake** (`--offline --tamper`)
1. **Attempt 1.** The model drafts the report. Claim C6 says: *"Total flagged debits in INR: 49,499.00 INR"*, with sources TXN-0105, TXN-0106, TXN-0107 and TXN-0108. Tamper mode then changes the value to **59,499.00** on purpose.
2. **Checks.** `numbers_match` re-runs C6's scope (flagged INR debits of this case) and finds those 4 transactions: 20,000 + 15,000 + 9,999 + 4,500 = **49,499.00**. 59,499.00 ≠ 49,499.00, so it reports:
   `C6: Total wrong: report says 59,499.00 INR, actual 49,499.00 INR (sources TXN-0105, TXN-0106, TXN-0107, TXN-0108).`
   The other 8 checks pass.
3. **Logged:** `loop_runs` row 1: attempt 1, 8 passed / 1 failed, the error text, result `retry`.
4. **Attempt 2.** The fix prompt sends this exact error and the previous report back. The model returns the report with C6 corrected to 49,499.00.
5. **Checks again:** all 9 pass. `loop_runs` row 2: result `passed`. The report is saved as a **DRAFT** (status `draft`) and waits for an analyst. It is *not* approved.
6. **The other path:** if the model had kept saying 59,499.00, attempt 3 would also fail. The loop would then stop with **needs manual attention**, keep the error, and still not approve anything.

**Analyst feedback loop:** built in Step 7, see below. **Build loop:** the 41 new tests run the loop with good, broken and never-fixed fake replies. `loop_runs` now records the numbers we'll measure later: how often a report passes on try 1, 2 or 3, and which checks fail most.

*Step 7: the analyst feedback loop (Loop B) is now built.*

**In simple words:** the checks (Loop A) make sure every fact *tallies* with the data. They can't judge whether the report is *good*: clear, complete, with the right emphasis. Only the analyst can. So every time an analyst changes a section or rejects a report, the app quietly writes down **what was there before, what the analyst wrote instead, which kind of change it was, and why**. Over time, these notes show patterns. People on the team (not the app) then use those patterns to improve the **prompt**, the **template** or the **checks**. The model itself is never retrained, and nothing changes automatically.

**Worked example (case A-1002, phishing):**
1. The loop passes and the draft opens on the review screen.
2. The analyst reads section 3 (timeline) and sees that the IMPS limit change (LOG-0204) is only mentioned in passing, while it is a key part of the story. They edit the section:
   - **Section:** `transaction_timeline`
   - **Before:** the model's lines
   - **After:** the same lines plus *"The IMPS daily limit was raised from 25,000 to 1,00,000 just before the transfers. [LOG-0204]"*
   - **Category:** Missing detail
   - **Reason:** "Limit change is key evidence and must be stated plainly"
3. The app saves this as one `analyst_feedback` row, writes an audit entry (`edit_section`), and labels the section *"analyst's own text - not re-checked"*.
4. The analyst clicks **Re-run checks on my edits**. The text check confirms LOG-0204 belongs to this case and that 25,000 and 1,00,000 appear in its records. Nothing gets approved automatically.
5. Weeks later, the team runs `show_feedback.py` and sees: *"transaction_timeline - Missing detail: 9 times"*, mostly about limit changes and new payees.
6. A person decides to add one line to `prompts/report_prompt.txt` ("always mention limit changes and new payees in the timeline") and raises `PROMPT_VERSION`. Because every run records its prompt version, Step 8's metrics can show whether edits of that kind go down afterwards.

*Step 8: measuring the loops (the build loop).*
- **Loop A in numbers:** first-time failure rate, average tries, how many needed manual attention, and which checks fail most. If `numbers_match` tops the list, the prompt's instructions on totals need work. If almost nothing fails first time, the checks may be too weak, and that's worth looking into too.
- **Loop B in numbers:** edit rate and the sections edited most. After someone improves the prompt or template for a section (and raises its version), the edit count for that section should go down. If it doesn't, the change didn't help.
- **Export:** keeps the loops honest outside the app. A report that never passed an analyst's approval can't leave the app looking final, because every page says "DRAFT - NOT APPROVED".

*Step 9:*
- **Loop A (report check loop):** two new tally checks guard the new input. `guidance_use` makes sure guidance never becomes evidence, and `past_report_copy` makes sure nothing leaks in from a past report. Their errors go back to the model in the fix prompt, like any other check, and they show up in the "checks that fail most" metric.
- **Loop B (analyst feedback):** the guideline documents are now one more thing feedback can improve. If analysts keep correcting how timelines are worded, a person can sharpen GL-02, re-run `ingest_knowledge.py`, and watch the timeline edit count on the metrics page. Prompts, templates, checks *and* guidelines can all be improved this way, and the model is still never trained.
- **Build loop:** `guidance.json` and `meta.json` record which guidance chunks each run used, so a change in quality can be traced back to a change in guidance.

*Step 8A:*
- **Loop A (report check loop):** unchanged inside. Around it:
  - only one loop can run per alert at a time
  - a loop that never got a readable reply no longer leaves an empty report; its attempts are still logged
- **Loop B (analyst feedback):** the "draft already exists" question stops accidental extra drafts, so feedback is given on the right draft. The case page lets the analyst read the evidence **before** generating.
- **Build loop:** 21 new tests. The look-alike case (A-1008 vs A-1003) is tested on the new case page too, and runs that keep no report are counted on the Metrics page.

*Step 8B:*
- **Loop A (report check loop):** it now runs only where there is evidence to check. Before this, a closed alert with no data made the loop fail 3 times on `sections_complete`. That was correct, but it wasted 3 tries.
- **Loop B (analyst feedback):** analysts no longer get empty reports for finished cases, so their edits and feedback are about real drafts.
- **Build loop:** this came from a real finding in the running app (RPT-0036/0037). 3 tests now guard it.

*Step 8C:*
- **Loop A (report check loop):** when the loop gives up after 3 tries, the analyst now sees in plain words which checks failed and why, so the manual check is quicker.
- **Loop B (analyst feedback):** a rejection's reason and category are shown back to every user, not only saved. This makes it easier to spot repeated reasons that should improve the prompts or checks.
- **Build loop:** 7 new tests, including one that shows a reason with `<script>` is displayed as text and never run.

## 6. How to run or test it
Open PowerShell and go to the project folder:
```powershell
cd C:\Users\banty\OneDrive\Desktop\fraud-report-generator
```
1. Check Python (it should say 3.10.x):
   ```powershell
   python --version
   ```
2. Create the empty tables (optional, because step 3 does this too):
   ```powershell
   python app/db_setup.py
   ```
3. Load the dummy data. You should see 8 "Loaded" lines and these row counts: alerts 10, customers 8, transactions 60, kyc_aml 8, devices_logs 39, and 0 for the other three tables.
   ```powershell
   python app/load_dummy_data.py
   ```
4. View cases:
   ```powershell
   python app/view_case.py A-1001
   python app/view_case.py A-1007    # look for the USD row and the reversal
   python app/view_case.py A-1006    # KYC "Last updated: (empty)"
   python app/view_case.py A-1003    # earlier alert A-0901 is listed
   python app/view_case.py A-9999    # wrong ID: shows the list of valid IDs
   ```
5. Compare against the answer key: open `data\expected\A-1007.json` and check that the flagged rows in the viewer match it.

To start over at any time, run step 3 again.

### Step 4: collector, timeline and tests
**One-time setup: create the virtual environment and install pytest**
```powershell
cd C:\Users\banty\OneDrive\Desktop\fraud-report-generator
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
```
(You only do this once. If `.venv` already exists, skip it.)

**Run the collector for one alert** (after loading the data with `python app/load_dummy_data.py`):
```powershell
python app/run_collector.py A-1001
python app/run_collector.py A-1006    # see TXN-0606 "data not available" and the empty KYC date
python app/run_collector.py A-1008    # only Rohan Mehra's records, nothing from A-1003
python app/run_collector.py A-9999    # clear error message
```

**Run all tests**
```powershell
.\.venv\Scripts\python -m pytest -v
```
You should see `75 passed`. The `-v` option lists each test by name, and you can leave it out for a short summary.

*Optional:* you can "activate" the virtual environment so that plain `python` uses it:
```powershell
.\.venv\Scripts\Activate.ps1
python -m pytest -v
```
If PowerShell says running scripts is disabled, run this once: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`. Or just keep using `.\.venv\Scripts\python`, which always works.

### Step 5: model call and report generator
**Important:** from now on, run scripts with the **`.venv` Python** (`.\.venv\Scripts\python`). The new libraries (`python-dotenv`, `requests`) are installed only there, so plain `python` would fail with "No module named 'dotenv'".

1. Install the new libraries (once):
   ```powershell
   cd C:\Users\banty\OneDrive\Desktop\fraud-report-generator
   .\.venv\Scripts\python -m pip install -r requirements.txt
   ```
2. Run the tests (no key needed, no real model called). You should see `104 passed`:
   ```powershell
   .\.venv\Scripts\python -m pytest -v
   ```
3. See the error message **before** you have a `.env`. It should say "No .env file found…":
   ```powershell
   .\.venv\Scripts\python app/run_generator.py A-1001
   ```
4. Set up `.env` (see "How to set up the .env file" above), then make a real draft:
   ```powershell
   .\.venv\Scripts\python app/load_dummy_data.py
   .\.venv\Scripts\python app/run_generator.py A-1001
   ```
5. Look at what was sent and received (the newest run folder):
   ```powershell
   $run = (Get-ChildItem runs\A-1001 | Sort-Object Name | Select-Object -Last 1).FullName
   Get-ChildItem $run
   notepad "$run\raw_reply.txt"
   ```
6. Try the tricky cases and read the claims yourself. They are **not checked** yet:
   ```powershell
   .\.venv\Scripts\python app/run_generator.py A-1006
   .\.venv\Scripts\python app/run_generator.py A-1007
   ```

### Step 6: the check loop
**The database changed** (new `duration_seconds` column), so reload it once:
```powershell
cd C:\Users\banty\OneDrive\Desktop\fraud-report-generator
.\.venv\Scripts\python app/load_dummy_data.py
```
1. Run all tests (no key needed). You should see `145 passed`:
   ```powershell
   .\.venv\Scripts\python -m pytest -v
   ```
2. **Free demo (no key):** watch the checks catch a deliberate mistake and the loop fix it:
   ```powershell
   .\.venv\Scripts\python app/run_loop.py A-1001 --offline --tamper
   ```
   You should see "Attempt 1 … FAILED" with a `Total wrong` error, then "Attempt 2 … PASSED".
3. The offline run without tampering passes on attempt 1:
   ```powershell
   .\.venv\Scripts\python app/run_loop.py A-1007 --offline
   ```
4. **With the real model** (needs `.env`):
   ```powershell
   .\.venv\Scripts\python app/run_loop.py A-1001
   .\.venv\Scripts\python app/run_loop.py A-1001 --tamper
   .\.venv\Scripts\python app/run_loop.py A-1008
   ```
   A real model may need 2 or 3 attempts, or end with "needs manual attention". That is the loop doing its job, not a crash.
5. Look at what was logged:
   ```powershell
   .\.venv\Scripts\python -c "import sqlite3; c=sqlite3.connect('data/fraud_poc.db'); [print(r) for r in c.execute('SELECT report_id, attempt_no, checks_passed, checks_failed, result, duration_seconds FROM loop_runs')]"
   ```
   The files for each attempt are in `runs\<alert>\<time>\attempt_N\`.

### Step 7: the web app
1. Install Flask and reload the database (new tables and demo users):
   ```powershell
   cd C:\Users\banty\OneDrive\Desktop\fraud-report-generator
   .\.venv\Scripts\python -m pip install -r requirements.txt
   .\.venv\Scripts\python app/load_dummy_data.py
   ```
2. *(Optional but recommended)* Add a secret key to `.env`. Print one:
   ```powershell
   .\.venv\Scripts\python -c "import secrets; print(secrets.token_hex(32))"
   ```
   then paste it as `FLASK_SECRET_KEY=...` in `.env` (`notepad .env`). Without it the app still works, but you are logged out whenever it restarts.
3. **To try it without a Gemini key**, put `MODEL_PROVIDER=offline` in `.env`, or set it only for this window:
   ```powershell
   $env:MODEL_PROVIDER = "offline"
   ```
4. Start the app:
   ```powershell
   .\.venv\Scripts\python app/web.py
   ```
   Open **http://127.0.0.1:5000** in your browser. Press `Ctrl+C` in PowerShell to stop it.
5. **Demo logins:** `analyst1` / `demo-analyst-1`, `compliance1` / `demo-compliance-1`, `admin1` / `demo-admin-1`. These are demo-only passwords; never reuse them.
6. Things to try as `analyst1`:
   - Generate A-1001, click a source ID chip, edit a section, then "Re-run checks on my edits".
   - Approve: choose your own rating and action. Then file.
   - Generate A-1008 and check that only Rohan **Mehra**'s data appears.
   - Reject a report: try without a reason (refused), then with one.
7. See the feedback that was collected:
   ```powershell
   .\.venv\Scripts\python app/show_feedback.py
   ```
8. Run all tests. You should see `172 passed` (from Step 8 onwards: `194 passed`):
   ```powershell
   .\.venv\Scripts\python -m pytest -v
   ```

### Step 8: metrics and export
1. Install the new libraries (once):
   ```powershell
   cd C:\Users\banty\OneDrive\Desktop\fraud-report-generator
   .\.venv\Scripts\python -m pip install -r requirements.txt
   ```
2. Run all tests. You should see `194 passed`:
   ```powershell
   .\.venv\Scripts\python -m pytest -v
   ```
   Only the new tests: `.\.venv\Scripts\python -m pytest -v tests/test_metrics.py tests/test_exporter.py`
3. Start the app (offline mode if you have no Gemini key):
   ```powershell
   $env:MODEL_PROVIDER = "offline"
   .\.venv\Scripts\python app/web.py
   ```
   Open http://127.0.0.1:5000.
4. **Metrics:** log in as `compliance1` / `demo-compliance-1` (or `admin1` / `demo-admin-1`) and click **Metrics**. On a fresh database it says "no data yet". As `analyst1`, generate a few reports, edit one, approve one, reject one, then look again. The analyst gets "403 Forbidden" on `/metrics`, as intended.
5. **Export:** on any review screen, use the **Export** links: full report or 2-page note, as PDF or Word. A draft file is named `..._DRAFT.pdf` and carries "DRAFT - NOT APPROVED" on every page. Approve the report and export again: the mark is gone and the approver's name and time appear.

### Step 9: ChromaDB guidance
**Does the first run download anything? Yes, twice, and only once each:**
- `pip install -r requirements.txt` downloads ChromaDB and its helper libraries (a few hundred MB).
- The **first** `ingest_knowledge.py` (or first search) downloads the local embedding model **all-MiniLM-L6-v2, about 80 MB**, into `C:\Users\<you>\.cache\chroma\onnx_models\`. It took about 1.5 minutes here. After that everything works **offline**.
- The tests download nothing.

1. Install the new libraries (once):
   ```powershell
   cd C:\Users\banty\OneDrive\Desktop\fraud-report-generator
   .\.venv\Scripts\python -m pip install -r requirements.txt
   ```
2. Build the guidance store (run it again whenever a file in `data/knowledge/` changes). You should see `Stored 35 chunks from 7 documents`:
   ```powershell
   .\.venv\Scripts\python app/ingest_knowledge.py
   ```
3. Ask it questions:
   ```powershell
   .\.venv\Scripts\python app/search_guidance_demo.py "when must a case be reported"
   .\.venv\Scripts\python app/search_guidance_demo.py "how do I describe the timeline"
   .\.venv\Scripts\python app/search_guidance_demo.py "best pizza in town"
   ```
   The first should show GL-01 chunks, the second GL-02, and the third "No guidance matches closely enough".
4. See guidance reach the prompt (free, offline model):
   ```powershell
   .\.venv\Scripts\python app/run_loop.py A-1003 --offline
   $run = (Get-ChildItem runs\A-1003 | Sort-Object Name | Select-Object -Last 1).FullName
   Get-Content "$run\guidance.json"
   Select-String -Path "$run\attempt_1\prompt.txt" -Pattern "=== GUIDANCE" -Context 0,6
   ```
5. Run all tests. At the end of Step 9 this showed `213 passed`; today (after Steps 8A–8C) it shows `352 passed`:
   ```powershell
   .\.venv\Scripts\python -m pytest -v
   ```
   Only the new tests: `.\.venv\Scripts\python -m pytest -v tests/test_vector_store.py tests/test_guidance_checks.py`

*No-download option:* `.\.venv\Scripts\python app/ingest_knowledge.py --fake` builds the store with the fake word-overlap embeddings. Search it with `--fake` too, and set `EMBEDDING_PROVIDER=fake` in `.env` so the app uses the same embeddings. It is for demos only; the results are less smart.

### Step 8A: case page, Generate guard, search, roles, "filed" rule
From the project folder, `C:\Users\banty\OneDrive\Desktop\fraud-report-generator`:

1. Run the new tests, then all tests. You should see `21 passed`, then `342 passed`:
   ```powershell
   .\.venv\Scripts\python -m pytest -v tests/test_step8a.py
   .\.venv\Scripts\python -m pytest -q
   ```
2. Start the app in offline demo mode (no API key needed, answers in about a second):
   ```powershell
   $env:MODEL_PROVIDER = "offline"
   .\.venv\Scripts\python app/web.py
   ```
3. Open http://127.0.0.1:5000 and try:
   - **As analyst** (`analyst1` / `demo-analyst-1`):
     - Click **A-1008** to see the case page; only Rohan **Mehra**'s data is there.
     - Click **Generate report** on A-1001. It already has drafts, so the "A draft already exists" question appears. Try Cancel, then Generate.
     - Search for `rohan`, then filter Alert status `closed` or Fraud type `account_takeover`.
     - The top bar has **no** Metrics or Audit log link, and typing `/metrics` or `/audit` gives "403".
   - **As compliance head** (`compliance1` / `demo-compliance-1`): **Metrics** is there; `/audit` gives 403.
   - **As admin** (`admin1` / `demo-admin-1`): **Metrics** and **Audit log** are both there.
4. Check the "filed" rule on its own. These tests try to file an alert with no report, with only a draft, and then with an approved report; only the last one may work:
   ```powershell
   .\.venv\Scripts\python -m pytest -v tests/test_step8a.py -k "filed"
   ```

### Step 8B: reports only for open alerts
1. Run the new tests, then all tests. You should see `3 passed`, then `345 passed`:
   ```powershell
   .\.venv\Scripts\python -m pytest -v tests/test_step8a.py -k "closed_alert or filed_alert"
   .\.venv\Scripts\python -m pytest -q
   ```
2. Start the app (offline demo mode, as above) and log in as `analyst1` / `demo-analyst-1`:
   - On the Alerts page, **A-0901** and **A-0902** show "No new reports (closed)" instead of a Generate button.
   - Click **A-0901**. The case page says "This alert is closed. Reports are made only for open alerts."
   - A-1001 to A-1008 still have the Generate button.

### Step 8C: show why a report failed or was rejected
1. Run the new tests, then all tests. You should see `7 passed`, then `352 passed`:
   ```powershell
   .\.venv\Scripts\python -m pytest -v tests/test_step8c.py
   .\.venv\Scripts\python -m pytest -q
   ```
2. Start the app in offline demo mode and log in as `analyst1` / `demo-analyst-1`:
   ```powershell
   $env:MODEL_PROVIDER="offline"; .\.venv\Scripts\python app/web.py
   ```
   - Generate a report for an open alert, then **Reject** it with a category and a reason.
   - The review page shows a red box: "REJECTED by analyst1 on …", the category and your reason.
   - Go back to Alerts. Under that report's badge there is a red line: "Reason: …".
   - Reports that already "need manual attention" show a line like "1 check failed: numbers don't match".

## 7. Words I should know
| Word | Meaning |
|---|---|
| **Script** | A Python file you run from the command line to do one job. |
| **Dummy case** | A made-up fraud case used for testing. |
| **Broken case** | A dummy case made tricky on purpose, to prove the checks catch mistakes. |
| **Expected facts / answer key** | The correct values for a case, written down in advance so reports can be compared against them. |
| **Loader** | A script that reads data files and puts the rows into the database. |
| **Reset / wipe** | Delete all tables and start empty. |
| **Flagged transaction** | A transaction the bank's fraud system included in the alert (`flagged_by_alert = 1`). |
| **Reversal** | A transaction that cancels an earlier one, e.g. money coming back because the receiving bank rejected it. |
| **Paise** | The decimal part of a rupee amount (49,999**.50**). |
| **Mule account** | An account used to pass stolen money along, often owned by someone recruited for this. |
| **Card-not-present (CNP)** | A card payment made online or by phone, using the card details without the physical card. |
| **SIM swap / UPI PIN reset** | Ways a fraudster takes control of the phone-based security of an account. |
| **Placeholder (`?`)** | A slot in an SQL query that is filled with a value safely, separate from the SQL text. |
| **SQL injection** | An attack in which someone sneaks SQL commands in through input. Placeholders prevent it. |
| **Foreign key / `REFERENCES`** | A rule that a column must point to an existing row in another table (e.g. an alert's `customer_id` must exist in `customers`). |
| **Reserved IP ranges** | IP addresses set aside for documentation, which never belong to a real computer. |
| **Function** | A named block of code that does one job, e.g. `collect_case(alert_id)`. |
| **Dictionary (dict)** | A Python structure of name → value pairs, e.g. `{"txn_id": "TXN-0101", "amount": 45000.0}`. |
| **Collector** | Code that gathers all the evidence for one case. |
| **Timeline** | All events of a case in one list, earliest first. |
| **Data gap** | Something missing from the data, recorded with the marker `"data not available"`. |
| **Matching log** | The login or access event that explains how a transaction was made. |
| **Tie-break** | A second sort rule used when two items are equal on the first rule (here, same time → sort by ID). |
| **Deterministic / repeatable** | It gives exactly the same result every time for the same input. |
| **pytest** | A Python tool that finds and runs test functions and reports pass/fail. |
| **Test / assert** | A test is a small function that checks one thing. `assert` means "this must be true, or the test fails". |
| **Fixture** | Shared setup that pytest prepares for tests, e.g. the temporary database. |
| **Parametrize** | Running the same test once for each value in a list (here, once per case). |
| **Virtual environment (.venv)** | A private Python setup for one project, with its own installed libraries. |
| **requirements.txt** | The list of outside libraries a project needs, with their versions. |
| **API** | A way for one program to use another over the internet, e.g. our code asking Gemini for text. |
| **API key** | A secret password that identifies you to an API. Keep it private. |
| **.env file** | A small text file of `NAME=value` settings, used for secrets and configuration that shouldn't live in code. |
| **python-dotenv** | A library that reads `.env` into the program's settings. |
| **requests** | A library for sending web (HTTP) requests. |
| **HTTP status code** | The number a web server sends back: 200 = OK, 401/403 = not allowed, 404 = not found, 429 = too many requests, 5xx = server problem. |
| **Timeout** | The maximum time we wait for an answer before giving up. |
| **Rate limit / quota** | How many requests you may send in a period. Going over it gives error 429. |
| **Prompt** | The full text we send to the model: instructions, format and data. |
| **Prompt template / slot** | Prompt text with placeholders like `{{CASE_DATA}}` that code fills in. |
| **Temperature** | A model setting for how "creative" answers are. 0 means as predictable as possible. |
| **Parse / parsing** | Turning text (like a JSON reply) into data the program can use. |
| **Code fence** | The ``` marks used in Markdown to wrap code. Models sometimes put them around JSON. |
| **Audit trail** | Saved records that show exactly what happened and when, so it can be checked later. |
| **Fake / mock** | A stand-in for a real thing in tests (here, a fake model that returns a fixed reply). |
| **monkeypatch** | A pytest tool that temporarily replaces something (e.g. the internet call) during one test. |
| **Ollama** | Free software that runs AI models on your own computer, so data doesn't leave it. |
| **`.gitignore`** | A list of files Git should never save. |
| **Tally check** | Code that recalculates a fact from the original records and compares it with what the report says. |
| **Loop A / report check loop** | Draft → check → fix → check, max 3 times, then a human. |
| **Attempt** | One go of the model at writing or fixing the report. |
| **Fix prompt** | The prompt that sends the exact errors back to the model and asks it to fix only those. |
| **Needs manual attention** | The status when errors remain after 3 attempts: a human must look. |
| **Tamper mode** | A test option that breaks one number on purpose to prove the checks catch it. |
| **Fake model / offline mode** | A rule-based stand-in for the AI, so tests and demos run without a key. It is not AI. |
| **Scope (re-run)** | Re-applying a claim's scope as a filter on the data, to find the full set of records it should cover. |
| **Duration** | How long something took, in seconds. |
| **Flask** | A small Python library for building web apps: it maps web addresses (routes) to Python functions. |
| **Route** | A web address the app answers, e.g. `/review/RPT-0001`. |
| **GET / POST** | GET = open a page. POST = send a form that changes something. |
| **Template (Jinja)** | An HTML file with `{{ slots }}` that Flask fills in. |
| **Session / cookie** | How the browser stays logged in: a small signed note the browser sends with each request. |
| **Password hash** | A one-way fingerprint of a password. We can check a typed password against it, but can't turn it back into the password. |
| **Role** | What kind of user someone is (analyst, compliance head, admin), which decides what they may do. |
| **CSRF token** | A hidden secret in every form, so other websites can't submit forms in your name. |
| **Audit log** | A permanent who/what/when record of important actions. |
| **Renderer** | Code that turns data (claims) into something people read (report text and HTML). |
| **Loop B / analyst feedback loop** | Saving every analyst change (before, after, category, reason) so people can improve prompts, templates and checks. |
| **Source ID chip** | The small clickable ID button after a statement, which shows the original record. |
| **HTTP 403 / 409** | 403 = you are not allowed. 409 = not possible in the current state (e.g. editing a filed report). |
| **Metric** | A number that measures how well something works. |
| **Rate / share** | A part divided by the whole, e.g. 2 of 4 = 50%. |
| **Average / fastest / slowest** | The total divided by the count / the smallest value / the largest value. |
| **"No data yet"** | Shown when there is nothing to calculate from. It is never replaced by a guess or a 0. |
| **Export** | Saving the report as a file (PDF or Word) to share or print. |
| **reportlab / python-docx** | Python libraries that create PDF / Word files. |
| **pypdf** | A library that reads PDF files. We use it only in tests, to check what is inside an exported PDF. |
| **Watermark** | Faint text printed across a page, like the diagonal "DRAFT". |
| **Page header** | Text at the top of every page of a Word document. |
| **Investigation note (2-page)** | A short version of the report, built by picking key lines from the full report. |
| **ChromaDB / vector database** | A database that finds text by **meaning**, not exact words. Used here only for guidelines and past reports. |
| **Embedding** | A list of numbers that represents the meaning of a text. Texts with similar meanings get similar numbers. |
| **Embedding function / model** | The thing that turns text into embeddings. Here: a local model (all-MiniLM-L6-v2) or a fake one for tests. |
| **Chunk** | A small piece of a document (about one paragraph) that is stored and searched on its own. |
| **Ingest** | Reading documents, splitting them into chunks and storing them in the vector database. |
| **Distance (cosine)** | How far apart two meanings are: 0 = the same, 1 = unrelated. We keep only matches at 0.60 or closer. |
| **Metadata** | Labels stored with each chunk (document ID, chunk number, type, title). |
| **Guidance** | Guideline and past-report text given to the model for wording, structure and rules. Never evidence. |
| **guidance_ids** | The optional claim field that lists guidance followed. It is separate from `source_ids` (evidence). |
| **Telemetry** | Usage data some software sends to its makers. Switched off here. |
| **RAG (retrieval-augmented generation)** | The general name for "search for relevant text, then give it to the model". It is what Step 9 does, for guidance only. |
| **Case page** | A read-only page that shows one alert's records. Opening it never generates anything. (Step 8A) |
| **Query string** | The part of a web address after `?`, e.g. `?q=rohan&status=open`. The search and filters use it. |
| **HTTP 403 / 409** | Answers from the server: 403 = "you are not allowed to do this", 409 = "conflict: this is already happening" (a second Generate for the same alert). |
| **Lock (`threading.Lock`)** | Makes sure only one request at a time can check and update the "generating now" list, so two clicks can't both get through. |
| **Database trigger** | A rule stored **inside** the database that runs on every change, e.g. "refuse 'filed' without an approved report". No page or script can skip it. |
| **`<dialog>`** | A built-in HTML pop-up box. Used for the "draft already exists" question. |
| **closed (alert status)** | An alert that was closed before this app existed and has no report here (A-0901, A-0902). Different from **filed**, which needs an approved report. |
| **Reason line** | The short red line under a report on the Alerts page that says why it was rejected, needs attention or was not generated. (Step 8C) |
| **Escaping** | Showing special characters like `<` as plain text, so text typed by a user (or written by the AI) can never run as code on the page. Jinja2 does it automatically. |

## 8. What comes next
~~Next we build the evidence collector.~~ Done in Step 4.

~~Next: the report template file~~ Done in Step 5.

~~Next: Step 6, the tally checks and the retry loop.~~ Done in Step 6.

~~Next: Step 7, the web screens, the report renderer and analyst feedback (Loop B).~~ Done in Step 7.

~~Next: Step 8, the metrics page and PDF/Word export.~~ Done in Step 8.

~~ChromaDB for guidelines and past reports~~ Done in Step 9.

**Development is finished (Step 10, 2026-12-01).** The design was updated to the as-built state (`docs/02-design.md`), and every requirement now has a status (end of `docs/01-requirements.md`).

~~Next: **Phase 4 (Testing)**, including the first run with the real Gemini model.~~ **Done** (Step 11, 2026-12-01 to 2026-12-07), see `docs/04-testing.md`. After that, Steps 8A, 8B and 8C were added (sections above). Next come Phase 5 (Deployment) and Phase 6 (Maintenance). The open items are listed below.

**After Step 8A (2026-12-08):** these design items were found and **not** built, because they weren't in this step. They're waiting for the user's decision:
- a loop attempts panel on the review screen (every try, its errors, its status)
- an APPROVED banner at the top of the review screen
- a "Back to Alerts" link on the review screen itself
- a feedback summary page

~~Generating a report for a `closed` alert is still allowed (open item O-12).~~ **Done in Step 8B (2026-12-11):** reports are made only for open alerts.

### Known limits (what this PoC does NOT do)
An honest list, checked against the code in Step 10 and **updated on 2026-12-16** (after Phase 4 testing and Steps 8A–8C).

**Data and connections**
- **Dummy data only.** 8 made-up cases and 2 earlier alerts. No real customer or bank data was ever used.
- **No live bank connections.** Alerts, transactions, KYC/AML and logs come from JSON files loaded into a local SQLite file, not from the bank's fraud system, core banking or log systems.
- **Only INR and USD, one account per customer.** These are the only patterns the dummy data covers.
- **ChromaDB holds 7 fake documents** (4 guidelines, 3 past reports), not real bank policy.

**The model**
- **Real Gemini was run in Phase 4, but only partly.** The API key is in `.env` (never in Git). 10 real runs completed and all 10 passed the 11 checks (cases A-1001…A-1003). Many other runs were stopped by Google: server overload (503), timeouts and the **free-tier limit of 20 requests per model per day**. Cases A-1004…A-1008 (including the broken cases B-1…B-3) have no completed real-model run yet; their demo reports come from the fake model and are labelled "offline demo, not AI". See `docs/04-testing.md`.
- **The Ollama (local model) option is not built.** `MODEL_PROVIDER=ollama` only shows a "not built yet" message.
- **No model training, by design.** Analyst feedback is only reported (`show_feedback.py`, metrics). People must change prompts, templates, checks or guidelines themselves.
- **The fake model is not AI.** It builds a correct report from fixed rules, for tests and demos only. A report from it proves the plumbing, not the quality of AI drafting.

**Checks and guidance**
- **The checks only cover what the claim format can express:** 5 claim types, with exact matches. They can't judge whether a report is *well argued*, only whether its facts tally. That judgement is the analyst's.
- **The text-equals-value check can be fooled by unusual wording** (e.g. "nine thousand"), which may cost an extra retry.
- **"Re-run checks on my edits" is a helper, not a guarantee.** It checks the figures, dates, IDs and names in edited text, but not the meaning of a sentence.
- **Guidance search isn't perfect.** "What must the report sections contain" found GL-01 before GL-04. The 0.60 limit was chosen from a handful of test questions.
- **The 2-page note uses simple fixed rules** (e.g. "first 4 lines"), not judgement about what matters most.

**App and security**
- **Generating a report needs an open alert.** Closed and filed alerts can't get new reports (Step 8B), by design.
- **Local only, on Flask's built-in development server.** It isn't a hardened web server and isn't meant to face a network (it listens on `127.0.0.1` only).
- **One SQLite file, built for one user at a time.** There's no backup, no encryption of stored data, and no protection against two people changing the same report at once.
- **"Generate report" makes the browser wait** until the loop finishes; there's no background job queue.
- **Demo users only.** Three users with demo passwords created by the loader. There's no user management, password change or reset, account lock-out, or session timeout.
- **The audit log is a normal table.** It records who/what/when, but can't prove it hasn't been edited directly in the database.
- **Reloading the dummy data wipes everything**, including reports, feedback, the audit log and users.
- **Database backups are plain copies** in `data/backups/`, made by hand before clean-ups. There is no automatic backup.

**Not built from the original design**
- The metrics page has no **"broken test cases caught"** panel and no **"results by prompt version"** panel. Both were in the original sketch. The prompt version is saved for every attempt, so the second panel could be added later.

**Not checked by a person**
- ~~**The exported PDF and Word files have only been checked by tests**, not looked at by eye for layout.~~ Exported PDFs were checked by eye in Phase 4 (Cycle 0).
